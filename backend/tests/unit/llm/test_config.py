from pathlib import Path

import pytest

from filing_analyst.llm.config import LlmConfig, available_providers, load_llm_config
from tests.unit.llm.conftest import CONFIG_YAML


def test_loads_providers_roles_prices(cfg: LlmConfig) -> None:
    assert cfg.providers["gemini"].allows_private is False
    assert [r.provider for r in cfg.roles["reasoning"]] == [
        "groq",
        "gemini",
        "openrouter",
        "ollama",
    ]
    assert cfg.prices["groq/big"].output_per_mtok == 2.0
    assert cfg.providers["groq"].max_attempts == 2 and cfg.providers["groq"].timeout_s == 60


def test_config_rejects_unknown_provider(tmp_path: Path) -> None:
    p = tmp_path / "bad.yaml"
    p.write_text(
        CONFIG_YAML.replace(
            "- {provider: ollama, model: small}\n  fast", "- {provider: nope, model: x}\n  fast"
        )
    )
    with pytest.raises(ValueError, match="nope"):
        load_llm_config(p)


def test_config_rejects_empty_role(tmp_path: Path) -> None:
    p = tmp_path / "bad.yaml"
    p.write_text(
        CONFIG_YAML.replace(
            "  fast:\n    - {provider: groq, model: small}\n"
            "    - {provider: ollama, model: small}\n",
            "  fast: []\n",
        )
    )
    with pytest.raises(ValueError, match="fast"):
        load_llm_config(p)


def test_available_providers_respects_env(cfg: LlmConfig) -> None:
    assert available_providers(cfg, {"GROQ_API_KEY": "k"}) == {"groq", "ollama"}
    assert available_providers(cfg, {"GROQ_API_KEY": ""}) == {"ollama"}


def test_shipped_config_is_valid() -> None:
    shipped = load_llm_config(Path(__file__).resolve().parents[3] / "config" / "llm.yaml")
    assert {"reasoning", "fast", "judge", "judge_secondary"} <= set(shipped.roles)
    assert shipped.providers["gemini"].allows_private is False
    assert shipped.providers["openrouter"].allows_private is False
    # NVIDIA API Trial ToS: inputs may be used to improve its models; no confidential data
    assert shipped.providers["nvidia"].allows_private is False


def test_nvidia_retries_a_throttle_for_about_a_minute() -> None:
    # NVIDIA's free tier throttles in bursts and sends no Retry-After (freeze Task 2, 2026-11-22)
    from filing_analyst.llm.resilience import throttle_delay

    shipped = load_llm_config(Path(__file__).resolve().parents[3] / "config" / "llm.yaml")
    waits = shipped.providers["nvidia"].max_attempts - 1
    assert sum(throttle_delay(a, rand=lambda: 0.0) for a in range(waits)) >= 30


def test_config_rejects_zero_max_attempts(tmp_path: Path) -> None:  # review I1
    p = tmp_path / "bad.yaml"
    p.write_text(
        CONFIG_YAML.replace("allows_private: true}", "allows_private: true, max_attempts: 0}", 1)
    )
    with pytest.raises(ValueError):
        load_llm_config(p)
