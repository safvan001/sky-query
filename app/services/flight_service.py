"""Flight status via AeroDataBox (RapidAPI) with short TTL cache and mock fallback."""

from __future__ import annotations

import hashlib
import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Any

import requests
from flask import current_app, has_app_context

from app.models.schemas import FlightSummary
from app.services.airport_data import get_airport_bundle, terminal_hint_for_airline

log = logging.getLogger(__name__)

_cache: dict[str, dict[str, Any]] = {}


def _config(key: str, default: Any = None) -> Any:
    if has_app_context():
        return current_app.config.get(key, default)
    from config import Config

    return getattr(Config, key, default)


def _cache_ttl() -> float:
    return float(_config("AERODATABOX_CACHE_TTL", 60))


def _cache_get(key: str) -> dict[str, Any] | None:
    entry = _cache.get(key)
    if not entry:
        return None
    if time.time() - entry["timestamp"] >= _cache_ttl():
        return None
    log.info("AeroDataBox cache HIT for %s", key)
    return entry["data"]


def _cache_set(key: str, data: dict[str, Any]) -> None:
    _cache[key] = {"data": data, "timestamp": time.time()}


def _headers() -> dict[str, str]:
    return {
        "X-RapidAPI-Key": _config("RAPIDAPI_KEY", ""),
        "X-RapidAPI-Host": _config("AERODATABOX_HOST", "aerodatabox.p.rapidapi.com"),
    }


def _api_error_detail(response: requests.Response) -> str | None:
    try:
        body = response.json()
        if isinstance(body, dict) and body.get("message"):
            return str(body["message"])
    except ValueError:
        pass
    return None


def _short_time(iso: str | None) -> str | None:
    if not iso:
        return None
    try:
        s = str(iso).replace("Z", "+00:00")
        if "T" in s:
            return s.replace("T", " ").split("+")[0].split("-00:00")[0][:19].rstrip()
    except Exception:
        pass
    return str(iso)


def _format_terminal(term: str | None) -> str | None:
    if not term:
        return None
    t = str(term).strip()
    if t.lower() in ("not available", "n/a", "-"):
        return None
    up = t.upper().replace("TERMINAL", "").strip()
    if up.startswith("T") and len(up) > 1 and up[1:].isdigit():
        return f"Terminal {up[1:]}"
    if t and not t[0].isdigit():
        return f"Terminal {t.replace('Terminal', '').strip()}"
    return f"Terminal {t}"


def _parse_delay(dep: dict[str, Any]) -> int | None:
    delay = dep.get("delay")
    if delay is None or delay == "Not available":
        return None
    try:
        return int(delay)
    except (TypeError, ValueError):
        return None


def _time_local(block: dict[str, Any], key: str) -> str | None:
    obj = block.get(key)
    if not isinstance(obj, dict):
        return None
    return _short_time(obj.get("local") or obj.get("utc"))


def _pick_best_flight(flights: list[dict[str, Any]]) -> dict[str, Any]:
    now = datetime.now(timezone.utc)

    def departure_distance(f: dict[str, Any]) -> float:
        try:
            dep = f.get("departure") or {}
            st = dep.get("scheduledTime") or {}
            dep_str = st.get("utc") or st.get("local")
            if not dep_str:
                return float("inf")
            s = str(dep_str).replace("Z", "+00:00")
            dep_time = datetime.fromisoformat(s)
            if dep_time.tzinfo is None:
                dep_time = dep_time.replace(tzinfo=timezone.utc)
            return abs((dep_time - now).total_seconds())
        except Exception:
            return float("inf")

    return min(flights, key=departure_distance)


def _raw_flight_to_summary(flight: dict[str, Any], original_query: str) -> FlightSummary:
    dep = flight.get("departure") or {}
    arr = flight.get("arrival") or {}
    num = str(flight.get("number") or original_query).upper().replace(" ", "")
    status_raw = flight.get("status") or "unknown"
    status = str(status_raw).replace("_", " ").strip().title()

    ap_dep = dep.get("airport") or {}
    ap_arr = arr.get("airport") or {}
    dep_iata = ap_dep.get("iata")
    arr_iata = ap_arr.get("iata")

    sched_dep = _time_local(dep, "scheduledTime")
    est_dep = _time_local(dep, "revisedTime") or sched_dep
    sched_arr = _time_local(arr, "scheduledTime")
    est_arr = _time_local(arr, "revisedTime") or sched_arr

    term_raw = dep.get("terminal")
    gate_raw = dep.get("gate")
    terminal = _format_terminal(term_raw) if term_raw not in (None, "", "Not available") else None
    gate = None if gate_raw in (None, "", "Not available") else str(gate_raw)

    return FlightSummary(
        flight_number=num,
        status=status,
        departure_airport=dep_iata,
        arrival_airport=arr_iata,
        scheduled_departure=sched_dep,
        estimated_departure=est_dep,
        scheduled_arrival=sched_arr,
        estimated_arrival=est_arr,
        terminal=terminal,
        gate=gate,
        delay_minutes=_parse_delay(dep),
        source="aerodatabox",
        raw={},
    )


def _fetch_live_flight(flight_number: str) -> FlightSummary | tuple[str, str]:
    """
    Return FlightSummary on success, or ('error', message) tuple on failure.
    """
    fn = flight_number.upper().replace(" ", "")

    # cache_key = f"flight:{fn}"
    # cached = _cache_get(cache_key)
    # if cached is not None:
    #     return _raw_flight_to_summary(cached, fn)

    base = _config("AERODATABOX_BASE_URL", "https://aerodatabox.p.rapidapi.com").rstrip("/")
    # OpenAPI: GET /flights/{searchBy}/{searchParam} — searchBy must be "Number" (PascalCase), not "number"
    url = f"{base}/flights/Number/{fn}"
    params = {"withAircraftImage": "false", "withLocation": "false"}
    try:
        response = requests.get(url, headers=_headers(), params=params, timeout=15)
    except requests.exceptions.Timeout:
        return "error", "Request timed out. Please try again."
    except requests.exceptions.ConnectionError:
        return "error", "Network error. Check your connection."
    except requests.RequestException as exc:
        log.warning("AeroDataBox request failed: %s", exc)
        return "error", "Could not retrieve flight data right now."

    if response.status_code == 200:
        data = response.json()
        flights = data if isinstance(data, list) else [data]
        flights = [f for f in flights if isinstance(f, dict)]
        if not flights:
            return "error", f"Flight {fn} not found."
        picked = _pick_best_flight(flights)
        # _cache_set(cache_key, picked)
        return _raw_flight_to_summary(picked, fn)

    if response.status_code == 404:
        return "error", f"Flight {fn} not found."

    if response.status_code == 429:
        return "error", "API rate limit reached. Please try again shortly."

    if response.status_code == 401:
        detail = _api_error_detail(response)
        return (
            "error",
            detail
            or "RapidAPI rejected the key (401). Check X-RapidAPI-Key in .env matches your RapidAPI dashboard.",
        )

    if response.status_code == 403:
        detail = _api_error_detail(response)
        return (
            "error",
            detail
            or (
                "Access denied (403). On RapidAPI, subscribe to AeroDataBox and ensure your plan "
                "includes the Flight Status endpoint (TIER 2: GET /flights/Number/{flightNumber})."
            ),
        )

    log.warning("AeroDataBox returned %s for %s", response.status_code, fn)
    detail = _api_error_detail(response)
    return (
        "error",
        detail or "Could not retrieve flight data right now.",
    )


def _mock_flight(flight_number: str) -> FlightSummary:
    """Deterministic demo data when no RapidAPI key is configured."""
    h = int(hashlib.sha256(flight_number.encode()).hexdigest(), 16)
    statuses = ["Scheduled", "On Time", "Boarding", "Delayed", "Departed"]
    status = statuses[h % len(statuses)]
    delay = (h % 120) if status == "Delayed" else 0
    if delay == 0 and status != "Delayed":
        delay_val: int | None = None
    else:
        delay_val = delay

    dep_hour = 6 + (h % 14)
    dep_min = (h % 55)
    base = datetime.now().replace(hour=dep_hour, minute=dep_min, second=0, microsecond=0)
    if base < datetime.now():
        base = base + timedelta(days=1)

    sched = base.strftime("%Y-%m-%d %H:%M")
    arr_dt = base + timedelta(hours=7 + (h % 6))
    sched_arr = arr_dt.strftime("%Y-%m-%d %H:%M")
    airline = flight_number[:2]
    static_term = terminal_hint_for_airline(airline)
    terminals = ["Terminal 2", "Terminal 3", "Terminal 4", "Terminal 5"]
    raw_term = static_term or terminals[h % len(terminals)]
    terminal_fmt = _format_terminal(raw_term) if raw_term else None
    gates = ["A10", "B22", "C05", "D18"]
    gate = gates[h % len(gates)]

    bundle = get_airport_bundle()
    dep_iata = "LHR"
    arr_pool = ["JFK", "DXB", "SIN", "DEL", "CDG"]
    arr = arr_pool[h % len(arr_pool)]

    return FlightSummary(
        flight_number=flight_number.upper(),
        status=status,
        departure_airport=dep_iata,
        arrival_airport=arr,
        scheduled_departure=sched,
        estimated_departure=sched,
        scheduled_arrival=sched_arr,
        estimated_arrival=sched_arr,
        terminal=terminal_fmt,
        gate=gate,
        delay_minutes=delay_val,
        source="mock",
        raw={
            "note": "Demo data — set RAPIDAPI_KEY for live AeroDataBox results.",
            "airport_context": bundle.get("name"),
        },
    )


def get_flight_summary(flight_number: str) -> FlightSummary:
    fn = flight_number.strip().upper().replace(" ", "")
    key = _config("RAPIDAPI_KEY", "")

    if not key:
        log.info("Using mock flight data for %s (RAPIDAPI_KEY not set)", fn)
        summary = _mock_flight(fn)
        if not summary.terminal:
            hint = terminal_hint_for_airline(fn[:2])
            if hint:
                summary.terminal = _format_terminal(hint)
        return summary

    result = _fetch_live_flight(fn)
    if isinstance(result, tuple):
        _, msg = result
        return FlightSummary(
            flight_number=fn,
            status=None,
            source="aerodatabox_error",
            error_message=msg,
        )

    live = result
    if not live.terminal:
        hint = terminal_hint_for_airline(fn[:2])
        if hint:
            live.terminal = _format_terminal(hint)
    return live
