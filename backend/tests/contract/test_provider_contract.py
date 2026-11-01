"""Provider contract: each provider's real responses must parse into our types.

Offline (default, CI): parse committed recordings in tests/fixtures/llm/<provider>/<scenario>.json.
Live (`pytest -m live tests/contract [--record]`): call each provider whose key is set, assert the
same contract, and optionally write the raw response body as the new fixture.
"""

import json
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest

from filing_analyst.agent.outputs import DraftOut
from filing_analyst.llm.config import LlmConfig, available_providers, load_llm_config
from filing_analyst.llm.provider import OpenAICompatProvider, build_payload
from filing_analyst.llm.structured import inline_refs, require_all
from filing_analyst.llm.types import ChatRequest, ChatResponse, Message, ToolSpec

BACKEND = Path(__file__).resolve().parents[2]
FIXTURES = BACKEND / "tests" / "fixtures" / "llm"
CONFIG = load_llm_config(BACKEND / "config" / "llm.yaml")

SCENARIOS: dict[str, ChatRequest] = {
    "tool_call": ChatRequest(
        messages=[
            Message(role="system", content="You are a helpful assistant. Use tools when asked."),
            Message(role="user", content="What is the weather in Pune? Use the tool."),
        ],
        tools=[
            ToolSpec(
                name="get_weather",
                description="Current weather for a city",
                parameters={
                    "type": "object",
                    "properties": {"city": {"type": "string"}},
                    "required": ["city"],
                },
            )
        ],
        tool_choice="required",
        max_tokens=200,
    ),
    "json_mode": ChatRequest(
        messages=[
            Message(role="system", content="Reply only with a JSON object."),
            Message(role="user", content="Return a JSON object with key answer set to 4 for 2+2."),
        ],
        response_format="json_object",
        max_tokens=200,
    ),
    # the agent's answer step: the provider must honour a JSON Schema (response_format json_schema)
    "json_schema": ChatRequest(
        messages=[
            Message(role="system", content="Answer using only the evidence. Reply in JSON."),
            Message(
                role="user",
                content='Evidence:\n<evidence id="E1">AAPL revenue FY2024: 391035000000 USD'
                "</evidence>\n\nQuestion: What was Apple's revenue in fiscal 2024?",
            ),
        ],
        response_format="json_object",
        json_schema=require_all(inline_refs(DraftOut.model_json_schema())),
        max_tokens=400,
        reasoning_effort="low",
    ),
}


def assert_contract(scenario: str, r: ChatResponse) -> None:
    if scenario == "tool_call":
        assert len(r.tool_calls) == 1 and r.tool_calls[0].name == "get_weather"
        assert str(r.tool_calls[0].arguments["city"]).lower() == "pune"
    elif scenario == "json_schema":
        out = DraftOut.model_validate_json(r.content or "")
        assert out.claims and "E1" in [str(c) for c in out.claims[0].citations]
    else:
        assert json.loads(r.content or "")["answer"] == 4
    assert r.usage is None or (r.usage.input_tokens > 0 and r.usage.output_tokens > 0)


def recorded() -> list[tuple[str, str, Path]]:
    return [(p.parent.name, p.stem, p) for p in sorted(FIXTURES.glob("*/*.json"))]


@pytest.mark.parametrize(
    ("provider", "scenario", "path"),
    recorded()
    or [
        pytest.param(
            "-",
            "-",
            Path(),
            marks=pytest.mark.skip(
                reason="no recorded provider fixtures yet; run `make record-llm-fixtures` with API keys"
            ),
        )
    ],
)
def test_recorded_fixture_honours_contract(provider: str, scenario: str, path: Path) -> None:
    body = json.loads(path.read_text())
    meta = body.pop("_recorded")
    r = OpenAICompatProvider.parse_response(provider, meta["model"], body, 0)
    assert_contract(scenario, r)


def model_for(cfg: LlmConfig, provider: str) -> str:
    for role in ("fast", *cfg.roles):
        for route in cfg.roles.get(role, []):
            if route.provider == provider:
                return route.model
    raise LookupError(provider)


def base_url(provider: str) -> str:
    """Config URL, or CONTRACT_<PROVIDER>_URL (e.g. Ollama at localhost from outside Compose)."""
    return os.environ.get(f"CONTRACT_{provider.upper()}_URL", CONFIG.providers[provider].base_url)


def live_providers() -> list[str]:
    names = sorted(available_providers(CONFIG, os.environ))
    if "ollama" in names:
        try:
            httpx.get(base_url("ollama").rstrip("/") + "/models", timeout=2)
        except httpx.HTTPError:
            names.remove("ollama")
    return names


@pytest.mark.live
@pytest.mark.parametrize("scenario", sorted(SCENARIOS))
@pytest.mark.parametrize("provider", live_providers() or ["none"])
async def test_live_contract(provider: str, scenario: str, request: pytest.FixtureRequest) -> None:
    if provider == "none":
        pytest.skip("no provider API keys set")
    cfg, model = CONFIG.providers[provider], model_for(CONFIG, provider)
    key = os.environ.get(cfg.api_key_env or "")
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    async with httpx.AsyncClient(timeout=cfg.timeout_s, headers=headers) as http:
        resp = await http.post(
            base_url(provider).rstrip("/") + "/chat/completions",
            json=build_payload(
                model,
                SCENARIOS[scenario],
                reasoning_effort=cfg.reasoning_effort,
                json_schema=scenario == "json_schema",
            ),
        )
    assert resp.status_code == 200, (
        f"{provider}/{model}: HTTP {resp.status_code}: {resp.text[:300]}"
    )
    body: dict[str, Any] = resp.json()
    assert_contract(scenario, OpenAICompatProvider.parse_response(provider, model, body, 0))
    if request.config.getoption("--record"):
        out = FIXTURES / provider / f"{scenario}.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        body["_recorded"] = {
            "provider": provider,
            "model": model,
            "date": datetime.now(UTC).date().isoformat(),
        }
        out.write_text(json.dumps(body, indent=2) + "\n")
