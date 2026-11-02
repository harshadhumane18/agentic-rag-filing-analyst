"""Typed application settings, loaded from FA_* environment variables and .env."""

import re
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ChunkStrategy = Literal["fixed", "section", "section_tables"]


def _all_strategies() -> list[ChunkStrategy]:
    return ["fixed", "section", "section_tables"]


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
    session_idle_s: int = Field(default=4 * 3600, ge=60)  # signed out after this much inactivity
    cookie_secure: bool = True
    # browser origins allowed to make state-changing requests with the session cookie
    allowed_origins: list[str] = ["http://localhost:3000"]

    llm_config_path: Path = Path("config/llm.yaml")
    llm_cache_enabled: bool = True
    llm_max_retry_wait_s: float = 5.0

    # SEC EDGAR fair access: a contact "Name email" is required on every request (no default).
    sec_user_agent: str | None = Field(default=None, validation_alias="SEC_USER_AGENT")
    sec_rate_limit_per_s: float = Field(default=5.0, gt=0, le=10)
    data_dir: Path = Path("data")

    embedding_model: str = "BAAI/bge-small-en-v1.5"
    embedding_dim: int = 384
    # ONNX threads per embedding model (None = all cores). With 2 concurrent jobs on a 16-core
    # machine, 8 each avoids the jobs fighting over cores.
    embedding_threads: int | None = None
    # cuda needs the GPU image (docker-compose.gpu.yml: onnxruntime-gpu + an NVIDIA device)
    embedding_device: Literal["cpu", "cuda"] = "cpu"
    # Which chunking strategies to embed for new filings (M3 compares them; see M1 report).
    chunk_strategies: list[ChunkStrategy] = Field(default_factory=_all_strategies, min_length=1)

    # Ingestion worker: its own least-privilege role (fa_worker), never the owner.
    db_worker_url: SecretStr | None = None
    worker_concurrency: int = Field(default=2, ge=1, le=8)
    job_lease_s: int = 600

    otel_exporter_otlp_endpoint: str | None = None
    otel_service_name: str = "filing-analyst-api"
    log_level: str = "INFO"

    # Agent (M4): per-run budgets (spec 8.1), the calculator sandbox and verification model.
    agent_max_steps: int = Field(default=8, ge=1, le=30)
    agent_max_tokens: int = Field(default=10_000, ge=1_000)
    agent_max_seconds: float = Field(default=90.0, gt=0)
    max_concurrent_runs: int = Field(default=8, ge=1)  # driven at once, all API processes
    max_concurrent_runs_per_team: int = Field(default=4, ge=1)
    run_lease_s: float = Field(
        default=30.0, gt=1
    )  # a dead process's runs are taken over after this
    sse_ping_s: float = Field(default=15.0, gt=0)  # keeps proxies from closing a quiet stream
    context_budget_tokens: int = Field(default=1_500, ge=200)
    calc_url: str = "http://calc:8080"
    nli_repo: str = "Xenova/nli-deberta-v3-xsmall"
    # textual-claim entailment cut-off, calibrated by `make eval-nli` (ADR-0010): 0.627 on the
    # dev split; every value from 0.50 to 0.627 classifies the set identically, 0.6 sits inside
    nli_threshold: float = Field(default=0.6, gt=0, lt=1)
    # second-layer prompt-injection classifier (local ONNX, ~740 MB; ADR-0014)
    injection_model_enabled: bool = True
    injection_model_repo: str = "protectai/deberta-v3-base-prompt-injection-v2"
    injection_threshold: float = Field(default=0.95, gt=0, lt=1)
    retrieval_config_path: Path = Path("config/retrieval.yaml")
    # Questions per minute (spec 11.1): each runs an agent, so this is the expensive endpoint
    rate_ask_per_user_per_min: int = Field(default=10, ge=1)
    # failed sign-ins in 15 minutes before a progressive lockout (per email) or a pause (per IP)
    # request bodies are capped in ASGI, before parsing; notes (multipart) get the larger cap
    max_body_bytes: int = Field(default=64 * 1024, ge=1024)
    max_upload_bytes: int = Field(default=2_200_000, ge=1024)
    max_pdf_pages: int = Field(default=200, ge=1)
    pdf_timeout_s: float = Field(default=20.0, gt=0)
    pdf_memory_mb: int = Field(default=512, ge=64)
    pdf_concurrency: int = Field(default=2, ge=1)  # PDF parses at once per API process
    max_note_chars: int = Field(default=2_000_000, ge=1)  # extracted text, any note type
    rate_upload_per_user_per_min: int = Field(default=10, ge=1)
    rate_upload_per_team_per_min: int = Field(default=30, ge=1)
    rate_resume_per_user_per_min: int = Field(default=6, ge=1)
    rate_resume_per_team_per_min: int = Field(default=30, ge=1)
    login_email_max_failures: int = Field(default=5, ge=1)  # per (email, IP): progressive lock
    login_email_global_max_failures: int = Field(default=50, ge=1)  # per email, from anywhere
    login_ip_max_failures: int = Field(default=30, ge=1)
    # peers whose X-Forwarded-For is believed (the Next proxy on the compose network)
    trusted_proxies: tuple[str, ...] = ("172.16.0.0/12", "10.0.0.0/8", "192.168.0.0/16")
    login_hash_concurrency: int = Field(default=4, ge=1)  # argon2 verifications at once
    # every MCP tool call, per API key and per team (search and fact lookups are cheap but
    # unbounded otherwise)
    rate_mcp_per_key_per_min: int = Field(default=30, ge=1)
    rate_mcp_per_team_per_min: int = Field(default=120, ge=1)
    rate_ask_per_team_per_min: int = Field(default=40, ge=1)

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
