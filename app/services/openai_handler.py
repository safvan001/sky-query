"""OpenAI GPT-4o-mini function-calling orchestration for the airline assistant."""

from __future__ import annotations

import json
import logging
import os
import threading
from typing import Any

from app.services.context_builder import build_context

log = logging.getLogger(__name__)

VOICE_MODE = True

_DEFAULT_MODEL = "gpt-4o-mini"

_VOICE_SUFFIX = """
Respond in short, natural spoken English sentences only.
Do not use bullet points, markdown, headers, or lists.
Keep answers under 3 sentences where possible.
"""

_ERR = "I'm sorry, I couldn't retrieve that right now. Please try again."

# ── Singleton OpenAI client ───────────────────────────────────────────────────
_openai_client: Any = None
_client_lock = threading.Lock()

# session_id → list of OpenAI message dicts (preserves full conversation history)
_sessions: dict[str, list[dict[str, Any]]] = {}
_sessions_lock = threading.Lock()


def _api_key() -> str:
    try:
        from flask import current_app, has_app_context

        if has_app_context():
            return (current_app.config.get("OPENAI_API_KEY") or "").strip()
    except Exception:
        pass
    return os.getenv("OPENAI_API_KEY", "").strip()


def _model_name() -> str:
    try:
        from flask import current_app, has_app_context

        if has_app_context():
            return current_app.config.get("OPENAI_MODEL", _DEFAULT_MODEL)
    except Exception:
        pass
    return os.getenv("OPENAI_MODEL", _DEFAULT_MODEL)


def _get_client() -> Any:
    """Return the module-level singleton OpenAI client, creating it if needed."""
    global _openai_client
    with _client_lock:
        if _openai_client is None:
            from openai import OpenAI

            _openai_client = OpenAI(api_key=_api_key())
            log.info("OpenAI client initialised (model=%s)", _model_name())
        return _openai_client


# ── Tool declarations (OpenAI JSON schema format) ─────────────────────────────

_TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "get_flight_status",
            "description": (
                "Get live flight status, gate, terminal, and delay for a flight. "
                "Use when the user asks about a specific flight number."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "flight_number": {
                        "type": "string",
                        "description": "IATA flight number e.g. BA256, EK101, 6E571",
                    }
                },
                "required": ["flight_number"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_airline_info",
            "description": (
                "Get baggage allowance, check-in times, cancellation, change policy, "
                "seat upgrade info, or contact for an airline."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "airline_code": {
                        "type": "string",
                        "description": "Two-character IATA airline code: BA, EK, AI, VS, or QF",
                    },
                    "info_type": {
                        "type": "string",
                        "description": "One of: baggage, checkin, cancellation, change, upgrade, contact",
                    },
                },
                "required": ["airline_code", "info_type"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_airport_info",
            "description": (
                "Get terminal, airline gate area hints, or general information for "
                "the static airport (Heathrow / LHR)."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "User question about terminals, lounges, or airport facilities",
                    }
                },
                "required": ["query"],
            },
        },
    },
]


# ── Session management ─────────────────────────────────────────────────────────

def _get_or_create_session(
    session_id: str,
    system_prompt: str,
) -> list[dict[str, Any]]:
    """Return existing messages list for the session or start a fresh one.

    The system message (with VOICE_SUFFIX when enabled) is injected only
    when the session is first created, preserving history across requests.
    """
    with _sessions_lock:
        if session_id not in _sessions:
            sp = system_prompt
            if VOICE_MODE:
                sp = f"{sp}\n{_VOICE_SUFFIX}"
            _sessions[session_id] = [{"role": "system", "content": sp}]
            log.info("New OpenAI chat session created: %s", session_id)
        return _sessions[session_id]


def clear_session(session_id: str) -> None:
    """Remove a session so the next message starts a fresh conversation."""
    with _sessions_lock:
        removed = _sessions.pop(session_id, None)
    if removed:
        log.info("OpenAI chat session cleared: %s", session_id)


# ── Main conversation logic ────────────────────────────────────────────────────

def _openai_conversation(
    session_id: str,
    system_prompt: str,
    user_query: str,
) -> str:
    # Import shared tool dispatcher from gemini_handler (same business logic)
    from app.services.gemini_handler import _dispatch_tool

    client = _get_client()
    messages = _get_or_create_session(session_id, system_prompt)

    messages.append({"role": "user", "content": user_query})

    for _ in range(12):
        try:
            response = client.chat.completions.create(
                model=_model_name(),
                messages=messages,
                tools=_TOOLS,
                tool_choice="auto",
            )
        except Exception as exc:
            log.exception("OpenAI API call failed: %s", exc)
            # Roll back the user message so history stays consistent
            if messages and messages[-1].get("role") == "user":
                messages.pop()
            return _ERR

        choice = response.choices[0]
        msg = choice.message

        # Store the assistant turn in history (tool_calls included if present)
        messages.append(msg.model_dump(exclude_unset=True))

        if not msg.tool_calls:
            # No tool calls — final text answer
            return (msg.content or "").strip() or _ERR

        # Execute every tool call the model requested
        for tc in msg.tool_calls:
            name = tc.function.name
            try:
                args: dict[str, Any] = json.loads(tc.function.arguments or "{}")
            except json.JSONDecodeError:
                args = {}

            result = _dispatch_tool(name, args)
            log.debug("Tool %s(%s) → %s", name, args, result[:120])

            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": tc.id,
                    "content": result,
                }
            )
        # Loop continues: next iteration sends tool results back to the model

    return _ERR


def chat_with_context(
    ctx: dict[str, Any],
    user_query: str,
    session_id: str = "default",
) -> str:
    key = _api_key()
    if not key:
        log.warning("OPENAI_API_KEY not set — cannot use OpenAI handler")
        return _ERR

    def _run() -> str:
        return _openai_conversation(session_id, ctx["system_prompt"], user_query)

    try:
        from flask import has_app_context

        if has_app_context():
            return _run()
    except Exception:
        pass

    from app import create_app
    from config import get_config

    with create_app(get_config()).app_context():
        return _run()


def chat(user_query: str, session_id: str = "default") -> str:
    ctx = build_context(user_query)
    return chat_with_context(ctx, user_query, session_id=session_id)
