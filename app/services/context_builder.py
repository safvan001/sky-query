"""Build Gemini system prompts from airline/intent detection and static JSON."""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.services.query_parser import extract_flight_number

_BASE_DIR = Path(__file__).resolve().parents[2]
_AIRLINE_JSON = _BASE_DIR / "data" / "airline_data.json"

AIRLINE_ALIASES: dict[str, str] = {
    "british airways": "BA",
    "british airway": "BA",
    "ba": "BA",
    "emirates": "EK",
    "ek": "EK",
    "air india": "AI",
    "airindia": "AI",
    "ai": "AI",
    "virgin atlantic": "VS",
    "virgin": "VS",
    "vs": "VS",
    "qantas": "QF",
    "qf": "QF",
}

_BASE_SYSTEM = """You are a helpful airline assistant.
You answer questions about flights, baggage, check-in, security, and travel policies.
When airline-specific data is provided below, use it to give precise answers.
For general travel questions not covered by the data, answer from your own knowledge.
Always be concise and speak naturally — responses will be read aloud.
If you don't know something, say so clearly rather than guessing.
"""


@lru_cache(maxsize=1)
def _load_airline_file() -> dict[str, Any]:
    if not _AIRLINE_JSON.is_file():
        return {}
    with open(_AIRLINE_JSON, encoding="utf-8") as f:
        return json.load(f)


def get_airline_data(airline_code: str) -> dict[str, Any] | None:
    code = (airline_code or "").strip().upper()
    data = _load_airline_file()
    return data.get("airlines", {}).get(code)


def detect_airline(query: str) -> str | None:
    q = (query or "").lower()

    def _alias_matches(alias: str) -> bool:
        if " " in alias.strip():
            return alias in q
        return re.search(rf"\b{re.escape(alias)}\b", q) is not None

    # Longest alias first so "british airways" wins over "ba"
    for alias in sorted(AIRLINE_ALIASES.keys(), key=len, reverse=True):
        if _alias_matches(alias):
            return AIRLINE_ALIASES[alias]

    fn = extract_flight_number(query or "")
    if fn and len(fn) >= 2:
        carrier = fn[:2].upper()
        if carrier in _load_airline_file().get("airlines", {}):
            return carrier

    m = re.search(
        r"\b(?:[A-Za-z]{2}|[A-Za-z]\d|\d[A-Za-z])\s*\d{1,4}\b",
        query or "",
        re.IGNORECASE,
    )
    if m:
        chunk = m.group(0).replace(" ", "").upper()
        carrier = chunk[:2]
        if carrier in _load_airline_file().get("airlines", {}):
            return carrier
    return None


def detect_intent(query: str) -> str:
    t = (query or "").lower()

    if any(
        k in t
        for k in (
            "baggage",
            "bag ",
            "bags",
            "luggage",
            "allowance",
            "weight",
            "suitcase",
        )
    ):
        return "baggage"
    if any(
        k in t
        for k in (
            "check in",
            "check-in",
            "checkin",
            "boarding pass",
            "online check",
        )
    ):
        return "checkin"
    if any(k in t for k in ("cancel", "cancellation", "refund")):
        return "cancellation"
    if any(k in t for k in ("rebook", "reschedule")) or (
        re.search(r"\bchange\b", t)
        and not re.search(r"\b(change policy|policy change)\b", t)
    ):
        return "change"
    if any(
        k in t
        for k in (
            "upgrade",
            "seat",
            "business class",
            "premium economy",
            "first class",
        )
    ):
        return "upgrade"
    if any(
        k in t
        for k in (
            "status",
            "delayed",
            "delay",
            "gate",
            "terminal",
            "where is",
            "where is flight",
            "what time",
            "when is flight",
            "boarding",
        )
    ):
        return "flight_status"
    if any(k in t for k in ("security", "liquid", "tsa", "customs", "screening")):
        return "security"
    if any(
        k in t
        for k in ("compensation", "rights", "eu261", "eu 261", "cancelled flight")
    ):
        return "rights"
    return "general"


def build_context(query: str) -> dict[str, Any]:
    airline_code = detect_airline(query)
    intent = detect_intent(query)
    data = _load_airline_file()
    airlines = data.get("airlines", {})
    general = data.get("general_policies", {})

    parts: list[str] = [_BASE_SYSTEM]

    if airline_code and airline_code in airlines:
        block = airlines[airline_code]
        title = block.get("name", airline_code).upper()
        parts.append(f"\n--- {title} DATA ---\n{json.dumps(block, indent=2)}")

    if intent in ("rights", "cancellation"):
        sec = general.get("cancelled_flight_rights")
        if sec:
            parts.append(
                "\n--- CANCELLED FLIGHT RIGHTS (REFERENCE) ---\n"
                f"{json.dumps(sec, indent=2)}"
            )

    if intent == "security":
        sec = general.get("security_tips")
        if sec:
            parts.append(
                f"\n--- SECURITY TIPS (REFERENCE) ---\n{json.dumps(sec, indent=2)}"
            )

    if intent == "general" and not airline_code:
        sec = general.get("arrive_before_flight")
        if sec:
            parts.append(
                "\n--- ARRIVAL AT AIRPORT (REFERENCE) ---\n"
                f"{json.dumps(sec, indent=2)}"
            )

    return {
        "system_prompt": "".join(parts),
        "airline_code": airline_code,
        "intent": intent,
    }
