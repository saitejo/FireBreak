"""Runtime configuration. Every value comes from the environment (or a local .env)."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # Storage. On Railway mount a volume at /data and set DATA_DIR=/data.
    DATA_DIR: str = "."
    DB_FILE: str = "firebreak.db"

    # Auth. When REQUIRE_API_KEY is false the guard API falls back to the demo workspace.
    REQUIRE_API_KEY: bool = False
    ADMIN_TOKEN: str = ""  # optional: protects policy approvals and workspace admin calls
    DEMO_API_KEY: str = ""  # optional fixed key for the demo workspace (otherwise generated)

    # Hindsight (memory)
    HINDSIGHT_BASE_URL: str = "https://api.hindsight.vectorize.io"
    HINDSIGHT_API_KEY: str = ""
    HINDSIGHT_BANK_PREFIX: str = "firebreak"
    HINDSIGHT_TIMEOUT_MS: int = 400
    HINDSIGHT_DECISION_TIMEOUT_MS: int = 3500

    # Groq (semantic judge, red-team mutator, rule proposer)
    GROQ_API_KEY: str = ""
    GROQ_GUARD_MODEL: str = "openai/gpt-oss-20b"
    GROQ_RED_MODEL: str = "openai/gpt-oss-120b"
    GROQ_FALLBACK_MODEL: str = "openai/gpt-oss-20b"
    GROQ_AGENT_MODEL: str = "openai/gpt-oss-120b"
    GROQ_PROMPT_GUARD_MODEL: str = "meta-llama/llama-prompt-guard-2-86m"
    GROQ_TIMEOUT_S: float = 2.5
    SEMANTIC_JUDGE: bool = True

    # Band AI alerts
    BAND_API_KEY: str = ""
    BAND_ROOM_ID: str = ""
    BAND_ALERT_HANDLE: str = ""  # who to @mention on alerts
    BAND_MIN_SEVERITY: str = "high"
    ALERT_WEBHOOK_URL: str = ""  # optional generic webhook (Slack-compatible JSON)

    # Behaviour
    STORE_RAW_PROMPTS: bool = False
    AUTO_PROMOTE_IN_ARENA: bool = True
    SCHEDULED_CAMPAIGN_MINUTES: int = 0  # 0 disables the always-on red team loop

    @property
    def db_path(self) -> str:
        return str(Path(self.DATA_DIR) / self.DB_FILE)

    @property
    def hindsight_enabled(self) -> bool:
        return bool(self.HINDSIGHT_API_KEY)

    @property
    def groq_enabled(self) -> bool:
        return bool(self.GROQ_API_KEY)

    @property
    def band_enabled(self) -> bool:
        return bool(self.BAND_API_KEY and self.BAND_ROOM_ID)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    s = Settings()
    Path(s.DATA_DIR).mkdir(parents=True, exist_ok=True)
    return s


def reset_settings_cache() -> None:
    get_settings.cache_clear()
    os.environ.pop("_FIREBREAK_SETTINGS", None)
