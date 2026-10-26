"""Typed application settings, loaded from FA_* environment variables and .env."""

import re
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="FA_", env_file=".env", extra="ignore")

    env: Literal["dev", "test", "prod"] = "dev"

    # SQLAlchemy URL (postgresql+psycopg://...) for the RLS-bound fa_app role. The API needs
    # only this. Owner credentials are for migrations/seed (read from env there); the API
    # container is started without them (ADR-0002).
    db_app_url: SecretStr
    db_owner_url: SecretStr | None = None
    app_db_password: SecretStr | None = None

    session_ttl_hours: int = 12
    cookie_secure: bool = True

    llm_config_path: Path = Path("config/llm.yaml")
    llm_cache_enabled: bool = True
    llm_max_retry_wait_s: float = 5.0

    # SEC EDGAR fair access: a contact "Name email" is required on every request (no default).
    sec_user_agent: str | None = Field(default=None, validation_alias="SEC_USER_AGENT")
    sec_rate_limit_per_s: float = Field(default=5.0, gt=0, le=10)
    data_dir: Path = Path("data")

    embedding_model: str = "BAAI/bge-small-en-v1.5"
    embedding_dim: int = 384

    # Ingestion worker: its own least-privilege role (fa_worker), never the owner.
    db_worker_url: SecretStr | None = None
    worker_concurrency: int = Field(default=2, ge=1, le=8)
    job_lease_s: int = 600

    otel_exporter_otlp_endpoint: str | None = None
    otel_service_name: str = "filing-analyst-api"
    log_level: str = "INFO"

    @field_validator("sec_user_agent")
    @classmethod
    def _contact_email(cls, v: str | None) -> str | None:
        if v is not None and not re.search(r"\S+@\S+\.\S+", v):
            raise ValueError(
                "SEC_USER_AGENT must contain a contact email, e.g. 'Jane Doe jane@x.com'"
            )
        return v


@lru_cache
def get_settings() -> Settings:
    return Settings()
