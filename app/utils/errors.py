"""Global error handlers and API error helpers."""

import logging
from typing import Any

from flask import Flask, jsonify
from werkzeug.exceptions import HTTPException

log = logging.getLogger(__name__)


def api_error(message: str, status_code: int = 400, **extra: Any) -> tuple[Any, int]:
    body: dict[str, Any] = {"ok": False, "error": message}
    if extra:
        body["details"] = extra
    return jsonify(body), status_code


def register_error_handlers(app: Flask) -> None:
    @app.errorhandler(HTTPException)
    def handle_http_exception(exc: HTTPException):
        log.warning("HTTP %s: %s", exc.code, exc.description)
        return api_error(exc.description or str(exc), status_code=exc.code or 500)

    @app.errorhandler(Exception)
    def handle_unexpected(exc: Exception):
        log.exception("Unhandled error: %s", exc)
        return api_error("Internal server error", status_code=500)
