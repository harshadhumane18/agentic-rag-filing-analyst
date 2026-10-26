import pytest

from filing_analyst.llm.config import LlmConfig
from filing_analyst.llm.errors import NoAllowedProviderError
from filing_analyst.llm.routing import resolve_routes
from filing_analyst.llm.types import DataClass

ALL = {"groq", "gemini", "openrouter", "ollama"}


def providers(cfg: LlmConfig, role: str, dc: DataClass, available: set[str]) -> list[str]:
    return [r.provider for r in resolve_routes(cfg, role, dc, available)]


def test_public_keeps_config_order(cfg: LlmConfig) -> None:
    assert providers(cfg, "reasoning", DataClass.PUBLIC, ALL) == [
        "groq",
        "gemini",
        "openrouter",
        "ollama",
    ]


def test_private_never_routes_to_training_providers(cfg: LlmConfig) -> None:
    for role in cfg.roles:
        assert set(providers(cfg, role, DataClass.PRIVATE, ALL)).isdisjoint(
            {"gemini", "openrouter"}
        )
    assert providers(cfg, "reasoning", DataClass.PRIVATE, ALL) == ["groq", "ollama"]


def test_unavailable_providers_skipped(cfg: LlmConfig) -> None:
    assert providers(cfg, "reasoning", DataClass.PUBLIC, {"gemini"}) == ["gemini"]


def test_private_with_only_disallowed_available_raises(cfg: LlmConfig) -> None:
    with pytest.raises(NoAllowedProviderError):
        resolve_routes(cfg, "reasoning", DataClass.PRIVATE, {"gemini", "openrouter"})


def test_unknown_role_raises_keyerror(cfg: LlmConfig) -> None:
    with pytest.raises(KeyError):
        resolve_routes(cfg, "nope", DataClass.PUBLIC, ALL)


def test_plain_string_private_is_still_filtered(cfg: LlmConfig) -> None:  # review M4
    assert providers(cfg, "reasoning", "private", ALL) == ["groq", "ollama"]  # type: ignore[arg-type]
