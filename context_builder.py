"""Shim: `from context_builder import build_context` from project root."""

from app.services.context_builder import (
    AIRLINE_ALIASES,
    build_context,
    detect_airline,
    detect_intent,
    get_airline_data,
)

__all__ = [
    "AIRLINE_ALIASES",
    "build_context",
    "detect_airline",
    "detect_intent",
    "get_airline_data",
]
