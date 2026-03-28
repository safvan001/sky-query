"""Register HTTP blueprints."""

from app.routes.api import bp as api_bp
from app.routes.ui import bp as ui_bp


def register_blueprints(app) -> None:
    app.register_blueprint(api_bp)
    app.register_blueprint(ui_bp)
