"""Data-class-aware routing: which (provider, model) routes may serve a request, in order."""

from filing_analyst.llm.config import LlmConfig, RouteConfig
from filing_analyst.llm.errors import NoAllowedProviderError
from filing_analyst.llm.types import DataClass


def resolve_routes(
    cfg: LlmConfig, role: str, data_class: DataClass, available: set[str]
) -> list[RouteConfig]:
    routes = [r for r in cfg.roles[role] if r.provider in available]
    if data_class != DataClass.PUBLIC:  # fail safe: anything not explicitly PUBLIC is private
        routes = [r for r in routes if cfg.providers[r.provider].allows_private]
    if not routes:
        raise NoAllowedProviderError(role, data_class)
    return routes
