"""Speech-to-text and text-to-speech helpers."""

from __future__ import annotations

import io
import logging
import os
import tempfile
from typing import BinaryIO

log = logging.getLogger(__name__)


def transcribe_audio_stream(stream: BinaryIO, filename: str | None = None) -> str:
    """
    Convert uploaded audio to text using Google Web Speech API (requires network).

    Works best with WAV; other formats depend on installed backends.
    """
    import speech_recognition as sr

    recognizer = sr.Recognizer()
    suffix = ""
    if filename and "." in filename:
        suffix = "." + filename.rsplit(".", 1)[-1].lower()

    # Windows: NamedTemporaryFile(delete=True) keeps the handle open; wave.open()
    # cannot open the same path until the temp file is closed. Write, close, then read.
    tmp_path: str | None = None
    try:
        with tempfile.NamedTemporaryFile(suffix=suffix or ".wav", delete=False) as tmp:
            tmp.write(stream.read())
            tmp.flush()
            tmp_path = tmp.name

        with sr.AudioFile(tmp_path) as source:
            audio = recognizer.record(source)

        try:
            text = recognizer.recognize_google(audio)
            return text.strip()
        except sr.UnknownValueError:
            log.warning("Speech not understood")
            raise ValueError("Could not understand audio") from None
        except sr.RequestError as exc:
            log.error("STT service error: %s", exc)
            raise RuntimeError("Speech recognition service unavailable") from exc
    finally:
        if tmp_path:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


def synthesize_speech(text: str, engine_name: str, lang: str = "en") -> tuple[bytes, str]:
    """
    Return (audio_bytes, mime_type).

    engine_name: 'gtts' (default, MP3) or 'pyttsx3' (WAV file bytes).
    """
    name = (engine_name or "gtts").lower()
    if name == "pyttsx3":
        return _tts_pyttsx3(text)
    return _tts_gtts(text, lang)


def _tts_gtts(text: str, lang: str) -> tuple[bytes, str]:
    from gtts import gTTS

    buf = io.BytesIO()
    tts = gTTS(text=text, lang=lang or "en")
    tts.write_to_fp(buf)
    return buf.getvalue(), "audio/mpeg"


def _tts_pyttsx3(text: str) -> tuple[bytes, str]:
    import pyttsx3

    engine = pyttsx3.init()
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
        out_path = tmp.name
    try:
        engine.save_to_file(text, out_path)
        engine.runAndWait()
        with open(out_path, "rb") as f:
            data = f.read()
        return data, "audio/wav"
    finally:
        try:
            os.unlink(out_path)
        except OSError:
            pass
