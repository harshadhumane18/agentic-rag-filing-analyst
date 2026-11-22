from filing_analyst.llm.config import RouteConfig
from filing_analyst.llm.families import family, same_family_judges


def r(provider: str, model: str) -> RouteConfig:
    return RouteConfig(provider=provider, model=model)


def test_families() -> None:
    assert family("groq", "openai/gpt-oss-120b") == "openai"
    assert family("ollama", "qwen2.5:7b-instruct") == "qwen"
    assert family("gemini", "gemini-flash-latest") == "google"
    assert family("x", "something-new") == "unknown"


def test_nemotron_is_nvidia_even_when_llama_based() -> None:
    assert family("nvidia", "nvidia/nemotron-3-ultra-550b-a55b") == "nvidia"
    assert family("nvidia", "nvidia/llama-3.3-nemotron-super-49b-v1") == "nvidia"


def test_the_freeze_pin_set_passes_the_family_guard() -> None:
    pins = {
        "reasoning": r("nvidia", "nvidia/nemotron-3-ultra-550b-a55b"),
        "judge": r("groq", "qwen/qwen3.8-27b"),
        "judge_secondary": r("groq", "openai/gpt-oss-120b"),
    }
    assert same_family_judges(pins) == []


def test_a_judge_from_the_answerers_family_is_flagged() -> None:
    pins = {"reasoning": r("groq", "openai/gpt-oss-120b"), "judge": r("groq", "openai/gpt-oss-20b")}
    assert same_family_judges(pins) == ["judge"]
    pins["reasoning"] = r("ollama", "qwen2.5:7b-instruct")
    pins["judge_secondary"] = r("ollama", "qwen2.5:7b-instruct")
    assert same_family_judges(pins) == ["judge_secondary"]
