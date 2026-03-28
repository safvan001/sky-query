"""Application configuration loaded from environment variables."""

import os
from pathlib import Path

from dotenv import load_dotenv

# Load .env from project root (same directory as this file's parent)
_env_path = Path(__file__).resolve().parent / ".env"
load_dotenv(_env_path)


class Config:
    """Base configuration."""

    SECRET_KEY = os.getenv("SECRET_KEY", "dev-change-me-in-production")
    DEBUG = os.getenv("FLASK_DEBUG", "false").lower() in ("1", "true", "yes")

    # AeroDataBox via RapidAPI: https://rapidapi.com/aerodatabox/api/aerodatabox
    RAPIDAPI_KEY = os.getenv("RAPIDAPI_KEY", "").strip()
    AERODATABOX_BASE_URL = os.getenv(
        "AERODATABOX_BASE_URL", "https://aerodatabox.p.rapidapi.com"
    ).rstrip("/")
    AERODATABOX_HOST = os.getenv("AERODATABOX_HOST", "aerodatabox.p.rapidapi.com")
    AERODATABOX_CACHE_TTL = int(os.getenv("AERODATABOX_CACHE_TTL", "60"))

    # Google Gemini (function calling for /query when set)
    GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
    GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash-lite")

    # OpenAI (alternative LLM backend)
    OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "").strip()
    OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini")

    # LLM provider selector: 'gemini' (default) or 'openai'
    LLM_PROVIDER = os.getenv("LLM_PROVIDER").lower().strip()
    print("LLM Provider is", LLM_PROVIDER)

    # Voice / TTS
    TTS_ENGINE = os.getenv("TTS_ENGINE", "gtts").lower()  # gtts | pyttsx3
    DEFAULT_AUDIO_LANGUAGE = os.getenv("DEFAULT_AUDIO_LANGUAGE", "en")

    # Paths
    BASE_DIR = Path(__file__).resolve().parent
    DATA_DIR = BASE_DIR / "data"

    LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()


class DevelopmentConfig(Config):
    DEBUG = True


class ProductionConfig(Config):
    DEBUG = False


def get_config(name: str | None = None) -> type[Config]:
    env = (name or os.getenv("FLASK_ENV", "development")).lower()
    if env == "production":
        return ProductionConfig
    return DevelopmentConfig
