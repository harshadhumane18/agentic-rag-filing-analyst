"""Typed application settings, loaded from FA_* environment variables and .env."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="FA_", env_file=".env", extra="ignore")

    env: Literal["dev", "test", "prod"] = "dev"

    # SQLAlchemy URLs (postgresql+psycopg://...). Owner runs migrations; app is RLS-bound.
    db_owner_url: SecretStr
    db_app_url: SecretStr
    app_db_password: SecretStr

    session_ttl_hours: int = 12
    cookie_secure: bool = True

    llm_config_path: Path = Path("config/llm.yaml")
    llm_cache_enabled: bool = True
    llm_max_retry_wait_s: float = 5.0

    otel_exporter_otlp_endpoint: str | None = None
    otel_service_name: str = "filing-analyst-api"
    log_level: str = "INFO"


@lru_cache
def get_settings() -> Settings:
    return Settings()
