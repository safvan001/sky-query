"""Load and query static Heathrow airport data."""

import json
import logging
from functools import lru_cache
from pathlib import Path
from typing import Any

from flask import current_app, has_app_context

log = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def _load_json(path: str) -> dict[str, Any]:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def get_airport_bundle() -> dict[str, Any]:
    """Return static LHR data; path from Flask config when available."""
    if has_app_context():
        data_dir = Path(current_app.config["DATA_DIR"])
    else:
        from config import Config

        data_dir = Config.DATA_DIR
    for name in ("heathrow_airport.json", "airport_wiki.json"):
        path = data_dir / name
        if path.is_file():
            return _load_json(str(path))
    log.warning("Missing airport data file in %s", data_dir)
    return {}


def terminal_hint_for_airline(airline_iata: str) -> str | None:
    """Best-effort terminal from static airline table (2-letter prefix)."""
    code = (airline_iata or "").strip().upper()[:2]
    if len(code) < 2:
        return None
    data = get_airport_bundle()
    for row in data.get("sample_airlines", []):
        if row.get("iata", "").upper() == code:
            return row.get("primary_terminal")
    return None
