"""Gemini function-calling orchestration for the airline assistant."""

from __future__ import annotations

import json
import logging
import os
import threading
from typing import Any

from google import genai
from google.genai import types
from google.genai.chats import Chat

from app.services.context_builder import build_context, get_airline_data

log = logging.getLogger(__name__)

VOICE_MODE = True

_DEFAULT_MODEL = "gemini-2.5-flash-lite"

_VOICE_SUFFIX = """
Respond in short, natural spoken English sentences only.
Do not use bullet points, markdown, headers, or lists.
Keep answers under 3 sentences where possible.
"""

_ERR = "I'm sorry, I couldn't retrieve that right now. Please try again."

_INFO_TYPE_TO_KEY: dict[str, str] = {
    "baggage": "baggage",
    "checkin": "checkin",
    "cancellation": "cancellation",
    "change": "change_policy",
    "upgrade": "seat_upgrade",
}

# ── Singleton Gemini client + session store ───────────────────────────────────
# The genai.Client.__del__ closes its httpx transport, so a local `client`
# variable going out of scope kills the connection for every stored Chat.
# We keep ONE module-level client alive for the full process lifetime.
_genai_client: genai.Client | None = None
_client_lock = threading.Lock()

# session_id → Chat object (each Chat auto-manages its own history)
_sessions: dict[str, Chat] = {}
_sessions_lock = threading.Lock()


def _get_client() -> genai.Client:
    """Return the module-level singleton Client, creating it if needed."""
    global _genai_client
    with _client_lock:
        if _genai_client is None:
            _genai_client = genai.Client(api_key=_api_key())
            log.info("Gemini client initialised")
        return _genai_client


def _api_key() -> str:
    try:
        from flask import current_app, has_app_context

        if has_app_context():
            return (current_app.config.get("GEMINI_API_KEY") or "").strip()
    except Exception:
        pass
    return os.getenv("GEMINI_API_KEY", "").strip()


def _model_name() -> str:
    try:
        from flask import current_app, has_app_context

        if has_app_context():
            return current_app.config.get("GEMINI_MODEL", _DEFAULT_MODEL)
    except Exception:
        pass
    return os.getenv("GEMINI_MODEL", _DEFAULT_MODEL)


# ── Tool implementations ───────────────────────────────────────────────────────

def _format_flight_tool_result(flight_number: str) -> str:
    from app.services.flight_service import get_flight_summary

    fn = (flight_number or "").strip().upper()
    if not fn:
        return "No flight number provided."
    s = get_flight_summary(fn)
    d = s.to_dict()
    if d.get("error_message"):
        return str(d["error_message"])
    parts: list[str] = [f"Flight {d.get('flight_number')}", f"status {d.get('status')}"]
    if d.get("departure_airport") or d.get("arrival_airport"):
        parts.append(f"route {d.get('departure_airport')} to {d.get('arrival_airport')}")
    if d.get("scheduled_departure"):
        parts.append(f"scheduled departure {d['scheduled_departure']}")
    if d.get("estimated_departure"):
        parts.append(f"estimated departure {d['estimated_departure']}")
    if d.get("scheduled_arrival"):
        parts.append(f"scheduled arrival {d['scheduled_arrival']}")
    if d.get("terminal"):
        parts.append(f"terminal {d['terminal']}")
    if d.get("gate"):
        parts.append(f"gate {d['gate']}")
    if d.get("delay_minutes") is not None:
        parts.append(f"delay minutes {d['delay_minutes']}")
    parts.append(f"data source {d.get('source')}")
    return ". ".join(parts)


def _tool_get_airline_info(airline_code: str, info_type: str) -> str:
    code = (airline_code or "").strip().upper()
    it = (info_type or "").strip().lower()
    rec = get_airline_data(code)
    if not rec:
        return "I don't have data for that airline yet."
    if it == "contact":
        return f"Contact {rec.get('name', code)}: {rec.get('contact', 'Not listed')}."
    key = _INFO_TYPE_TO_KEY.get(it)
    if not key or key not in rec:
        return f"No {info_type} information on file for {code}."
    return json.dumps(rec[key], indent=2)


def _tool_get_airport_info(query: str) -> str:
    from app.services.airport_data import get_airport_bundle

    data = get_airport_bundle()
    if not data:
        return "No static airport data is loaded."
    ql = (query or "").lower()
    lines: list[str] = [
        f"{data.get('name', 'Airport')} ({data.get('iata', '')}), "
        f"{data.get('city', '')}, {data.get('country', '')}."
    ]
    for t in data.get("terminals", []):
        nm = (t.get("name") or "").lower()
        tid = (t.get("id") or "").lower()
        desc = t.get("description") or ""
        if not ql.strip() or "terminal" in ql or tid in ql or nm in ql or "lounge" in ql or "heathrow" in ql:
            lines.append(f"{t.get('name')}: {desc}")
    for a in data.get("sample_airlines", []):
        an = (a.get("name") or "").lower()
        ai = (a.get("iata") or "").lower()
        if ai in ql or an in ql:
            lines.append(
                f"{a.get('name')} typically uses terminal {a.get('primary_terminal')} at this airport."
            )
    if data.get("notes") and ("note" in ql or len(lines) < 4):
        lines.append(str(data["notes"]))
    out = " ".join(lines)
    return out[:8000] if len(out) > 8000 else out


def _dispatch_tool(name: str, args: dict[str, Any]) -> str:
    try:
        if name == "get_flight_status":
            return _format_flight_tool_result(str(args.get("flight_number", "")))
        if name == "get_airline_info":
            return _tool_get_airline_info(
                str(args.get("airline_code", "")),
                str(args.get("info_type", "")),
            )
        if name == "get_airport_info":
            return _tool_get_airport_info(str(args.get("query", "")))
    except Exception as exc:
        log.exception("Tool %s failed: %s", name, exc)
        return f"Tool error: {exc}"
    return f"Unknown tool: {name}"


# ── Tool declarations ──────────────────────────────────────────────────────────

def _schema_object(
    *,
    properties: dict[str, types.Schema],
    required: list[str],
) -> types.Schema:
    return types.Schema(
        type=types.Type.OBJECT,
        properties=properties,
        required=required,
    )


def _string_schema(description: str) -> types.Schema:
    return types.Schema(type=types.Type.STRING, description=description)


def _build_tools() -> types.Tool:
    fd_flight = types.FunctionDeclaration(
        name="get_flight_status",
        description=(
            "Get live flight status, gate, terminal, and delay for a flight. "
            "Use when the user asks about a specific flight number."
        ),
        parameters=_schema_object(
            properties={
                "flight_number": _string_schema(
                    "IATA flight number e.g. BA256, EK101, 6E571",
                ),
            },
            required=["flight_number"],
        ),
    )
    fd_airline = types.FunctionDeclaration(
        name="get_airline_info",
        description=(
            "Get baggage allowance, check-in times, cancellation, change policy, "
            "seat upgrade info, or contact for an airline."
        ),
        parameters=_schema_object(
            properties={
                "airline_code": _string_schema(
                    "Two-character IATA airline code: BA, EK, AI, VS, or QF",
                ),
                "info_type": _string_schema(
                    "One of: baggage, checkin, cancellation, change, upgrade, contact",
                ),
            },
            required=["airline_code", "info_type"],
        ),
    )
    fd_airport = types.FunctionDeclaration(
        name="get_airport_info",
        description=(
            "Get terminal, airline gate area hints, or general information for the "
            "static airport (Heathrow / LHR)."
        ),
        parameters=_schema_object(
            properties={
                "query": _string_schema(
                    "User question about terminals, lounges, or airport facilities",
                ),
            },
            required=["query"],
        ),
    )
    return types.Tool(function_declarations=[fd_flight, fd_airline, fd_airport])


def _build_config(system_prompt: str) -> types.GenerateContentConfig:
    system = system_prompt
    if VOICE_MODE:
        system = f"{system}\n{_VOICE_SUFFIX}"
    return types.GenerateContentConfig(
        system_instruction=system,
        tools=[_build_tools()],
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
    )


# ── Session management ─────────────────────────────────────────────────────────

def _get_or_create_chat(session_id: str, system_prompt: str) -> Chat:
    """Return an existing Chat for the session, or create a new one.

    The system prompt is only applied when the session is first created.
    Subsequent calls for the same session_id reuse the same Chat object,
    preserving the full conversation history across HTTP requests.
    """
    with _sessions_lock:
        if session_id not in _sessions:
            config = _build_config(system_prompt)
            _sessions[session_id] = _get_client().chats.create(
                model=_model_name(),
                config=config,
            )
            log.info("New chat session created: %s", session_id)
        return _sessions[session_id]


def clear_session(session_id: str) -> None:
    """Remove a session so the next message starts a fresh conversation."""
    with _sessions_lock:
        removed = _sessions.pop(session_id, None)
    if removed:
        log.info("Chat session cleared: %s", session_id)


# ── Main conversation logic ────────────────────────────────────────────────────

def _gemini_conversation(session_id: str, system_prompt: str, user_query: str) -> str:
    chat = _get_or_create_chat(session_id, system_prompt)

    try:
        response = chat.send_message(user_query)
    except Exception as exc:
        log.exception("Gemini send_message failed: %s", exc)
        return _ERR

    for _ in range(12):
        try:
            fcs = response.function_calls
            print("Function calls are", fcs)
            if not fcs:
                # response.text skips thought/reasoning parts (thinking models).
                # If it returns None, fall back to ALL text parts including thoughts.
                text_out = (response.text or "").strip()
                print("Text out is", text_out)
                if not text_out:
                    text_out = _extract_any_text(response)
                    print("Text out is2", text_out)
                if text_out:
                    print("Text out is3", text_out)
                    return text_out
                log.warning("Gemini returned empty text (candidates=%s)", response.candidates)
                break

            fr_parts: list[types.Part] = []
            for fc in fcs:
                name = fc.name or ""
                print("Name is", name)
                args = dict(fc.args or {})
                print("Args are", args)
                result = _dispatch_tool(name, args)
                print("Result is", result)
                log.debug("Tool %s(%s) → %s", name, args, result[:120])
                fr_parts.append(
                    types.Part.from_function_response(
                        name=name,
                        response={"result": result},
                    ),
                )
            try:
                response = chat.send_message(fr_parts)
            except Exception as exc:
                log.exception("Gemini tool follow-up failed: %s", exc)
                return _ERR
        except Exception as exc:
            log.exception("Gemini loop error: %s", exc)
            return _ERR

    return _ERR


def _extract_any_text(response: Any) -> str:
    """Fallback: collect ALL text parts including thought/reasoning parts.

    Thinking models (e.g. gemini-2.5-flash-lite) sometimes return a response
    where every part has thought=True, so response.text (which skips thought
    parts) returns None.  We still want the spoken answer, which is the last
    non-empty text in the parts list.
    """
    try:
        parts = (
            response.candidates[0].content.parts
            if response.candidates
            and response.candidates[0].content
            and response.candidates[0].content.parts
            else []
        )
        # Prefer the last non-empty text part (usually the final answer)
        texts = [p.text for p in parts if isinstance(p.text, str) and p.text.strip()]
        if texts:
            return texts[-1].strip()
    except Exception as exc:
        log.debug("_extract_any_text failed: %s", exc)
    return ""


def chat_with_context(
    ctx: dict[str, Any],
    user_query: str,
    session_id: str = "default",
) -> str:
    key = _api_key()
    if not key:
        return _ERR

    def _run_gemini() -> str:
        return _gemini_conversation(session_id, ctx["system_prompt"], user_query)

    try:
        from flask import has_app_context

        if has_app_context():
            return _run_gemini()
    except Exception:
        pass

    from app import create_app
    from config import get_config

    with create_app(get_config()).app_context():
        return _run_gemini()


def chat(user_query: str, session_id: str = "default") -> str:
    ctx = build_context(user_query)
    return chat_with_context(ctx, user_query, session_id=session_id)
