"""Shim: run from project root, e.g. `python -c \"from gemini_handler import chat\"`."""

from app.services.gemini_handler import VOICE_MODE, chat, chat_with_context

__all__ = ["VOICE_MODE", "chat", "chat_with_context"]
