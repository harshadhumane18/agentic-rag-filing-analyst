"""LLM provider/role/price configuration loaded from config/llm.yaml."""

from collections.abc import Mapping
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class ProviderConfig(_Frozen):
    name: str
    base_url: str
    api_key_env: str | None
    allows_private: bool
    timeout_s: float = Field(default=60.0, gt=0)
    max_attempts: int = Field(default=2, ge=1)
    reasoning_effort: bool = False  # accepts the `reasoning_effort` request field
    json_schema: bool = False  # accepts response_format type json_schema (contract-tested)


class RouteConfig(_Frozen):
    provider: str
    model: str


class Price(_Frozen):
    input_per_mtok: float
    output_per_mtok: float


class Limit(_Frozen):
    """A model's quota on its provider (free tiers): calls wait for it instead of drawing 429s."""

    requests_per_min: float | None = None
    tokens_per_min: float | None = None


class LlmConfig(_Frozen):
    providers: dict[str, ProviderConfig]
    roles: dict[str, list[RouteConfig]]
    prices: dict[str, Price] = {}
    limits: dict[str, Limit] = {}  # "provider/model" -> quota

    @model_validator(mode="after")
    def _check_routes(self) -> "LlmConfig":
        for role, routes in self.roles.items():
            if not routes:
                raise ValueError(f"role {role!r} has no routes")
            for r in routes:
                if r.provider not in self.providers:
                    raise ValueError(f"role {role!r} names unknown provider {r.provider!r}")
        return self


def load_llm_config(path: Path) -> LlmConfig:
    raw = yaml.safe_load(path.read_text())
    providers = {name: {"name": name, **spec} for name, spec in raw["providers"].items()}
    return LlmConfig.model_validate({**raw, "providers": providers})


def available_providers(cfg: LlmConfig, env: Mapping[str, str]) -> set[str]:
    return {
        name for name, p in cfg.providers.items() if p.api_key_env is None or env.get(p.api_key_env)
    }
