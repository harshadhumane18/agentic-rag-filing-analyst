"""Model families (M12 12.2): a judge from the answerer's own family grades its own habits, so
an eval run refuses that pairing unless it is explicitly allowed (and then says so)."""

from filing_analyst.llm.config import RouteConfig

_FAMILIES = (
    ("nemotron", "nvidia"),  # first: NVIDIA also ships Llama-based "llama-*-nemotron" models
    ("gpt-oss", "openai"),
    ("gpt-", "openai"),
    ("qwen", "qwen"),
    ("gemini", "google"),
    ("gemma", "google"),
    ("llama", "meta"),
    ("mistral", "mistral"),
    ("mixtral", "mistral"),
    ("deepseek", "deepseek"),
    ("claude", "anthropic"),
)


def family(provider: str, model: str) -> str:
    m = model.lower()
    for marker, fam in _FAMILIES:
        if marker in m:
            return fam
    return "unknown"


def same_family_judges(pins: dict[str, RouteConfig]) -> list[str]:
    """Judge roles whose model shares the answerer's (reasoning) family."""
    answer = pins.get("reasoning")
    if answer is None:
        return []
    fam = family(answer.provider, answer.model)
    return [
        role
        for role in ("judge", "judge_secondary")
        if role in pins
        and fam != "unknown"
        and family(pins[role].provider, pins[role].model) == fam
    ]
