"""Flask application factory."""

import logging

from flask import Flask
from flasgger import Swagger

from app.utils.errors import register_error_handlers
from app.utils.logging_config import setup_logging


def create_app(config_object: type | None = None) -> Flask:
    """Create and configure the Flask application."""
    from config import get_config

    app = Flask(__name__)
    cfg = config_object or get_config()
    app.config.from_object(cfg)

    setup_logging(app)
    register_error_handlers(app)

    # Swagger / OpenAPI-style docs
    app.config["SWAGGER"] = {
        "title": "Sky Query — Airline Voice Assistant API",
        "version": "1.0.0",
        "description": "REST API for flight lookups and voice-enabled queries (Heathrow-focused).",
    }
    Swagger(app)

    from app.routes import register_blueprints

    register_blueprints(app)

    log = logging.getLogger(__name__)
    log.info("Application initialized (env=%s)", app.config.get("ENV", "development"))

    return app
