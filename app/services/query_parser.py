"""Lightweight intent detection and flight number extraction."""

import re
from dataclasses import dataclass

# IATA-style flight numbers: BA256, 6E571 (IndiGo), B6 123; optional space before digits
# Carrier = 2 chars: two letters, or letter+digit, or digit+letter (IATA airline designators)
_FLIGHT_PATTERN = re.compile(
    r"\b(?:"
    r"[A-Za-z]{2}"  # BA, AI
    r"|[A-Za-z]\d"  # B6, W3
    r"|\d[A-Za-z]"  # 6E, 4U
    r")\s*(\d{1,4})\b",
    re.IGNORECASE,
)


@dataclass
class ParsedQuery:
    raw_text: str
    normalized_text: str
    flight_number: str | None
    intent: str


_INTENT_RULES: list[tuple[str, tuple[str, ...]]] = [
    ("delay", ("delay", "delayed", "late", "on time", "ontime")),
    ("terminal", ("terminal", "which terminal", "what terminal")),
    ("gate", ("gate", "which gate", "what gate")),
    (
        "time",
        (
            "when",
            "what time",
            "schedule",
            "departure time",
            "arrival time",
            "departs",
            "arrives",
        ),
    ),
    ("status", ("status", "state", "update", "information", "info")),
]


def extract_flight_number(text: str) -> str | None:
    if not text:
        return None
    m = _FLIGHT_PATTERN.search(text)
    if not m:
        return None
    return m.group(0).replace(" ", "").upper()


def detect_intent(text: str) -> str:
    t = text.lower()
    for intent, keywords in _INTENT_RULES:
        for kw in keywords:
            if kw in t:
                return intent
    return "status"


def parse_user_query(text: str) -> ParsedQuery:
    print("Text is", text)
    normalized = " ".join((text or "").split())
    print("Normalized is", normalized)
    flight = extract_flight_number(normalized)
    print("Flight Number is", flight)
    intent = detect_intent(normalized)
    print("Intent is", intent)
    return ParsedQuery(
        raw_text=text or "",
        normalized_text=normalized,
        flight_number=flight,
        intent=intent,
    )


def build_spoken_reply(
    intent: str,
    flight_number: str,
    summary: dict,
    query_text: str = "",
) -> str:
    """Human-readable sentence for assistants / TTS."""
    err = summary.get("error_message")
    if err:
        return str(err)

    status = summary.get("status") or "unknown"
    term = summary.get("terminal")
    gate = summary.get("gate")
    sched_dep = summary.get("scheduled_departure")
    est_dep = summary.get("estimated_departure")
    delay = summary.get("delay_minutes")
    dep_ap = summary.get("departure_airport")
    arr_ap = summary.get("arrival_airport")

    prefix = f"Flight {flight_number}"

    if intent == "delay":
        if delay is not None and delay > 0:
            return f"{prefix} is delayed by approximately {delay} minutes."
        if status and "delay" in status.lower():
            return f"{prefix} is reported as delayed."
        return f"{prefix} does not show a significant delay in the latest data."

    if intent == "terminal":
        if term:
            return f"{prefix} is scheduled to depart from {term}."
        return f"{prefix} does not have a terminal listed in the current data."

    if intent == "gate":
        if gate:
            return f"{prefix} is listed at gate {gate}."
        if term:
            return f"{prefix} has no gate assigned yet; it departs from {term}."
        return f"{prefix} does not have gate information available."

    if intent == "time":
        t_lower = (query_text or "").lower()
        arrival_focus = "arrival" in t_lower or "arrive" in t_lower or "landing" in t_lower
        if arrival_focus:
            time_str = summary.get("estimated_arrival") or summary.get("scheduled_arrival")
            if time_str:
                return f"{prefix} is scheduled to arrive at {time_str} at {arr_ap or 'the destination airport'}."
            return f"{prefix} does not have a published arrival time in the feed."
        time_str = est_dep or sched_dep
        route = ""
        if dep_ap or arr_ap:
            route = f" Route: {dep_ap or 'unknown'} to {arr_ap or 'unknown'}."
        if time_str:
            return f"{prefix} is scheduled to depart at {time_str}.{route}".strip()
        return f"{prefix} does not have a published departure time in the feed.{route}".strip()

    # status (default)
    bits = [f"{prefix} current status is {status}."]
    if sched_dep:
        bits.append(f"Scheduled departure: {sched_dep}.")
    if term:
        bits.append(f"Terminal: {term}.")
    if delay is not None and delay > 0:
        bits.append(f"Approximate delay: {delay} minutes.")
    return " ".join(bits)
