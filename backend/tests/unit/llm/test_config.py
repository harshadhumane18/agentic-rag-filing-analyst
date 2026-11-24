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


CONFIG_DIR = Path(__file__).resolve().parents[3] / "config"


def test_the_qwen_judge_is_paced_at_groqs_published_limit() -> None:
    # Groq response header x-ratelimit-limit-tokens: 8000 for qwen/qwen3.8-27b (2026-11-22)
    shipped = load_llm_config(CONFIG_DIR / "llm.yaml")
    assert shipped.limits["groq/qwen/qwen3.8-27b"].tokens_per_min == 8000


def test_the_eval_config_changes_speed_only() -> None:
    # llm.eval.yaml (freeze eval runs) may only pace calls and retry longer: the same providers,
    # endpoints, privacy rules, model routes and prices, so a run's answers don't depend on it
    main = load_llm_config(CONFIG_DIR / "llm.yaml").model_dump()
    ev = load_llm_config(CONFIG_DIR / "llm.eval.yaml").model_dump()
    for cfg in (main, ev):
        cfg.pop("limits")
        for p in cfg["providers"].values():
            p.pop("max_attempts")
    assert ev == main


def test_the_eval_config_holds_nvidia_to_the_owners_rate() -> None:
    ev = load_llm_config(CONFIG_DIR / "llm.eval.yaml")
    assert ev.limits["nvidia/nvidia/nemotron-3-ultra-550b-a55b"].requests_per_min == 20
    assert ev.limits["groq/qwen/qwen3.8-27b"].tokens_per_min == 8000
    # Groq 429s the judge in bursts even under 8K tokens/min (hybrid dev run a741a10a, 2026-11-24)
    assert ev.providers["groq"].max_attempts >= 6
