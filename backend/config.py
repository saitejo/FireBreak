"""Configuration management for FIREBREAK v2.0."""

from __future__ import annotations

from functools import lru_cache
import os
from pathlib import Path

try:
    from pydantic_settings import BaseSettings, SettingsConfigDict

    _HAS_PYDANTIC_SETTINGS = True
except ImportError:
    _HAS_PYDANTIC_SETTINGS = False
    try:
        from pydantic import BaseModel as BaseSettings  # type: ignore[assignment]
    except ImportError:
        BaseSettings = object  # type: ignore[assignment,misc]


def _load_dotenv_fallback(env_path: Path) -> None:
    """Populate os.environ from .env when pydantic-settings is unavailable."""
    if not env_path.exists():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        os.environ.setdefault(key, value)


if _HAS_PYDANTIC_SETTINGS:

    class Settings(BaseSettings):
        """Application settings loaded from environment variables and .env."""

        model_config = SettingsConfigDict(
            env_file=".env",
            env_file_encoding="utf-8",
            extra="ignore",
        )

        HINDSIGHT_BASE_URL: str = "https://api.hindsight.vectorize.io"
        HINDSIGHT_LOCAL_URL: str = "http://localhost:8888"
        HINDSIGHT_API_KEY: str = ""

        GROQ_API_KEY: str = ""
        GROQ_RED_MODEL: str = "openai/gpt-oss-120b"
        GROQ_GUARD_MODEL: str = "qwen/qwen3-32b"
        GROQ_FALLBACK_MODEL: str = "llama-3.3-70b-versatile"

        BAND_API_KEY: str = ""
        BAND_BASE_URL: str = "https://app.band.ai"
        FIREBREAK_SUPPORT_AGENT_ID: str = ""
        FIREBREAK_BILLING_AGENT_ID: str = ""
        FIREBREAK_OPS_AGENT_ID: str = ""

        OFFLINE_FALLBACK: bool = False
        DB_PATH: str = "firebreak.db"

else:

    class Settings(BaseSettings):  # type: ignore[no-redef]
        """Fallback settings when pydantic-settings is not installed."""

        HINDSIGHT_BASE_URL: str = "https://api.hindsight.vectorize.io"
        HINDSIGHT_LOCAL_URL: str = "http://localhost:8888"
        HINDSIGHT_API_KEY: str = ""

        GROQ_API_KEY: str = ""
        GROQ_RED_MODEL: str = "openai/gpt-oss-120b"
        GROQ_GUARD_MODEL: str = "qwen/qwen3-32b"
        GROQ_FALLBACK_MODEL: str = "llama-3.3-70b-versatile"

        BAND_API_KEY: str = ""
        BAND_BASE_URL: str = "https://app.band.ai"
        FIREBREAK_SUPPORT_AGENT_ID: str = ""
        FIREBREAK_BILLING_AGENT_ID: str = ""
        FIREBREAK_OPS_AGENT_ID: str = ""

        OFFLINE_FALLBACK: bool = False
        DB_PATH: str = "firebreak.db"

        def __init__(self, **kwargs: object) -> None:
            _load_dotenv_fallback(Path(".env"))
            values: dict[str, object] = {
                "HINDSIGHT_BASE_URL": os.getenv(
                    "HINDSIGHT_BASE_URL", "https://api.hindsight.vectorize.io"
                ),
                "HINDSIGHT_LOCAL_URL": os.getenv(
                    "HINDSIGHT_LOCAL_URL", "http://localhost:8888"
                ),
                "HINDSIGHT_API_KEY": os.getenv("HINDSIGHT_API_KEY", ""),
                "GROQ_API_KEY": os.getenv("GROQ_API_KEY", ""),
                "GROQ_RED_MODEL": os.getenv("GROQ_RED_MODEL", "openai/gpt-oss-120b"),
                "GROQ_GUARD_MODEL": os.getenv("GROQ_GUARD_MODEL", "qwen/qwen3-32b"),
                "GROQ_FALLBACK_MODEL": os.getenv(
                    "GROQ_FALLBACK_MODEL", "llama-3.3-70b-versatile"
                ),
                "BAND_API_KEY": os.getenv("BAND_API_KEY", ""),
                "BAND_BASE_URL": os.getenv("BAND_BASE_URL", "https://app.band.ai"),
                "FIREBREAK_SUPPORT_AGENT_ID": os.getenv(
                    "FIREBREAK_SUPPORT_AGENT_ID", ""
                ),
                "FIREBREAK_BILLING_AGENT_ID": os.getenv(
                    "FIREBREAK_BILLING_AGENT_ID", ""
                ),
                "FIREBREAK_OPS_AGENT_ID": os.getenv("FIREBREAK_OPS_AGENT_ID", ""),
                "OFFLINE_FALLBACK": os.getenv("OFFLINE_FALLBACK", "false").lower()
                in {"1", "true", "yes", "on"},
                "DB_PATH": os.getenv("DB_PATH", "firebreak.db"),
            }
            values.update(kwargs)
            if BaseSettings is object:
                for k, v in values.items():
                    setattr(self, k, v)
            else:
                super().__init__(**values)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings."""
    return Settings()
