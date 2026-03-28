"""LLM router — dispatches queries to Gemini or OpenAI based on LLM_PROVIDER.

Set LLM_PROVIDER=openai in .env to use GPT-4o-mini.
Set LLM_PROVIDER=gemini (or leave unset) to use Gemini (default).

Both handlers expose the same interface:
    chat_with_context(ctx, user_query, session_id) -> str
    clear_session(session_id) -> None
    chat(user_query, session_id) -> str
"""

from __future__ import annotations

import logging
import os
from typing import Any

log = logging.getLogger(__name__)


def _provider() -> str:
    """Return the configured LLM provider name ('gemini' or 'openai')."""
    try:
        from flask import current_app, has_app_context

        if has_app_context():
            return (current_app.config.get("LLM_PROVIDER") or "gemini").lower().strip()
    except Exception:
        pass
    return os.getenv("LLM_PROVIDER", "gemini").lower().strip()


def _gemini():
    from app.services import gemini_handler
    return gemini_handler


def _openai():
    from app.services import openai_handler
    return openai_handler


def _handler():
    """Return the correct handler module for the active provider."""
    provider = _provider()
    print("Provider is", provider)
    if provider == "openai":
        log.debug("LLM router → OpenAI")
        return _openai()
    log.debug("LLM router → Gemini")
    return _gemini()


# ── Public interface (mirrors each handler's API) ─────────────────────────────

def chat_with_context(
    ctx: dict[str, Any],
    user_query: str,
    session_id: str = "default",
) -> str:
    return _handler().chat_with_context(ctx, user_query, session_id=session_id)



def clear_session(session_id: str) -> None:
    _handler().clear_session(session_id)


def chat(user_query: str, session_id: str = "default") -> str:
    return _handler().chat(user_query, session_id=session_id)
