"""REST API: flight lookup and voice/text queries."""

from __future__ import annotations

import base64
import logging
from typing import Any

from flask import Blueprint, current_app, jsonify, request

from app.models.schemas import QueryResult
from app.services.context_builder import build_context
from app.services.flight_service import get_flight_summary
from app.services.llm_router import chat_with_context, clear_session
from app.services.query_parser import build_spoken_reply, extract_flight_number, parse_user_query
from app.services.voice_service import synthesize_speech, transcribe_audio_stream
from app.utils.errors import api_error

log = logging.getLogger(__name__)

bp = Blueprint("api", __name__)


def _truthy(val: str | None) -> bool:
    if val is None:
        return False
    return val.lower() in ("1", "true", "yes", "on")


def _want_tts() -> bool:
    if _truthy(request.args.get("tts")):
        return True
    if request.is_json and isinstance(request.json, dict):
        if _truthy(request.json.get("tts")):
            return True
    if _truthy(request.form.get("tts")):
        return True
    return False


def _resolve_query_text() -> str:
    if request.is_json and request.json:
        t = request.json.get("text")
        if t is not None:
            return str(t).strip()

    form_text = request.form.get("text")
    if form_text:
        return form_text.strip()

    if "audio" in request.files:
        audio = request.files["audio"]
        if audio.filename:
            return transcribe_audio_stream(audio.stream, audio.filename)

    return ""


def _resolve_session_id() -> str:
    if request.is_json and isinstance(request.json, dict):
        sid = (request.json.get("session_id") or "").strip()
        if sid:
            return sid
    sid = (request.form.get("session_id") or "").strip()
    if sid:
        return sid
    return "default"


@bp.before_request
def _log_request():
    log.debug("%s %s", request.method, request.path)


@bp.route("/query", methods=["POST"])
def query():
    """
    Process a natural-language flight question (text or voice).
    ---
    tags:
      - Query
    consumes:
      - application/json
      - multipart/form-data
    parameters:
      - in: body
        name: body
        schema:
          type: object
          properties:
            text:
              type: string
              example: What terminal is flight BA256?
      - in: query
        name: tts
        type: boolean
        required: false
        description: If true, include base64-encoded audio (MP3/WAV) of the reply
      - in: query
        name: lang
        type: string
        required: false
        description: Language code for gTTS (default en)
    responses:
      200:
        description: Structured answer
        schema:
          type: object
          properties:
            ok:
              type: boolean
            message:
              type: string
            parsed:
              type: object
            flight:
              type: object
            audio_mime:
              type: string
            audio_base64:
              type: string
    """
    want_tts = _want_tts()

    try:
        text = _resolve_query_text()
    except ValueError as exc:
        return api_error(str(exc), status_code=400)
    except RuntimeError as exc:
        return api_error(str(exc), status_code=503)

    if not text:
        return api_error(
            "Provide JSON {\"text\": \"...\"}, form field text, or multipart file 'audio'.",
            status_code=400,
        )

    if current_app.config.get("GEMINI_API_KEY"):
        session_id = _resolve_session_id()
        log.debug("Gemini query | session=%s | text=%r", session_id, text)
        ctx = build_context(text)
        print("Text is", text)
        print("Context is", ctx)
        try:
            message = chat_with_context(ctx, text, session_id=session_id)
        except Exception:
            log.exception("Gemini chat failed")
            return api_error("Assistant temporarily unavailable.", status_code=503)
        fn_guess = extract_flight_number(text)
        result = QueryResult(
            intent=ctx.get("intent", "general"),
            flight_number=fn_guess,
            message=message,
            flight=None,
        )
        payload = _build_payload(result, include_audio=want_tts)
        payload["parsed"]["engine"] = "gemini"
        payload["parsed"]["airline_code"] = ctx.get("airline_code")
        return jsonify(payload)

    parsed = parse_user_query(text)
    if not parsed.flight_number:
        result = QueryResult(
            intent=parsed.intent,
            flight_number=None,
            message=(
                "I could not find a flight number in your message. "
                "Try something like BA256 or AI1234."
            ),
            flight=None,
        )
        payload = _build_payload(result, include_audio=want_tts)
        payload["parsed"]["engine"] = "regex"
        return jsonify(payload)

    summary = get_flight_summary(parsed.flight_number)
    message = build_spoken_reply(
        parsed.intent,
        summary.flight_number,
        summary.to_dict(),
        query_text=parsed.normalized_text,
    )

    result = QueryResult(
        intent=parsed.intent,
        flight_number=summary.flight_number,
        message=message,
        flight=summary.to_dict(),
    )

    payload = _build_payload(result, include_audio=want_tts)
    payload["parsed"]["engine"] = "regex"
    return jsonify(payload)


def _build_payload(result: QueryResult, include_audio: bool) -> dict[str, Any]:
    body: dict[str, Any] = {
        "ok": True,
        "message": result.message,
        "parsed": {
            "intent": result.intent,
            "flight_number": result.flight_number,
        },
        "flight": result.flight,
    }
    if include_audio and result.message:
        engine = current_app.config.get("TTS_ENGINE", "gtts")
        lang = current_app.config.get("DEFAULT_AUDIO_LANGUAGE", "en")
        try:
            audio_bytes, mime = synthesize_speech(result.message, engine, lang=lang)
            body["audio_mime"] = mime
            body["audio_base64"] = base64.b64encode(audio_bytes).decode("ascii")
        except Exception as exc:
            log.exception("TTS failed: %s", exc)
            body["audio_error"] = "Text-to-speech failed; text response is still valid."
    return body


@bp.route("/flight/<flight_number>", methods=["GET"])
def flight_detail(flight_number: str):
    """
    Get structured flight information by IATA flight number.
    ---
    tags:
      - Flights
    parameters:
      - in: path
        name: flight_number
        type: string
        required: true
        example: BA256
    responses:
      200:
        description: Flight record
    """
    fn = flight_number.strip().upper()
    if not fn or len(fn) < 3:
        return api_error("Invalid flight number", status_code=400)

    summary = get_flight_summary(fn)
    return jsonify(
        {
            "ok": True,
            "flight": summary.to_dict(),
        }
    )


@bp.route("/session/clear", methods=["POST"])
def session_clear():
    """Clear a conversation session so the next message starts fresh.
    ---
    tags:
      - Session
    parameters:
      - in: body
        name: body
        schema:
          type: object
          properties:
            session_id:
              type: string
    responses:
      200:
        description: Session cleared
    """
    session_id = _resolve_session_id()
    clear_session(session_id)
    return jsonify({"ok": True, "cleared": session_id})


@bp.route("/health", methods=["GET"])
def health():
    """Liveness probe."""
    return jsonify({"ok": True, "service": "sky-query"})
