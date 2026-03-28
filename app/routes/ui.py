"""Browser UI: chat assistant."""

from flask import Blueprint, render_template

bp = Blueprint("ui", __name__)


@bp.route("/")
def chat():
    return render_template("chat.html")
