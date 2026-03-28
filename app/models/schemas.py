"""Structured response models (serializable dicts)."""

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class FlightSummary:
    flight_number: str
    status: str | None = None
    departure_airport: str | None = None
    arrival_airport: str | None = None
    scheduled_departure: str | None = None
    estimated_departure: str | None = None
    scheduled_arrival: str | None = None
    estimated_arrival: str | None = None
    terminal: str | None = None
    gate: str | None = None
    delay_minutes: int | None = None
    source: str = "unknown"
    error_message: str | None = None
    raw: dict[str, Any] = field(default_factory=dict)

    def to_dict(self, *, include_raw: bool = False) -> dict[str, Any]:
        d = asdict(self)
        if not include_raw:
            d.pop("raw", None)
        return d


@dataclass
class QueryResult:
    intent: str
    flight_number: str | None
    message: str
    flight: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
