from decimal import Decimal
from typing import Any

import httpx
import respx

from filing_analyst.llm.accounting import CallRecord
from filing_analyst.llm.types import DataClass
from filing_analyst.metrics import REGISTRY, observe_llm
from tests.unit.agent.test_graph import ScriptedLlm, deps, run
from tests.unit.llm.test_client import GEMINI, GROQ, chat, make_client, ok  # noqa: F401  # fixture


def value(name: str, **labels: str) -> float:
    return REGISTRY.get_sample_value(name, labels) or 0.0


def test_llm_calls_tokens_cost_and_cache_hits_are_counted() -> None:
    base = {"provider": "groq", "model": "m-test"}
    before = value("fa_llm_tokens_total", **base, direction="input")
    rec = CallRecord(
        None,
        None,
        "reasoning",
        "groq",
        "m-test",
        DataClass.PUBLIC,
        "ok",
        None,
        0,
        120,
        30,
        800,
        Decimal("0.002"),
    )
    observe_llm(rec)
    observe_llm(
        CallRecord(
            None,
            None,
            "reasoning",
            "groq",
            "m-test",
            DataClass.PUBLIC,
            "cache_hit",
            None,
            0,
            120,
            30,
            0,
            Decimal(0),
        )
    )
    assert value("fa_llm_tokens_total", **base, direction="input") == before + 120
    assert value("fa_llm_calls_total", role="reasoning", **base, status="cache_hit") >= 1
    assert value("fa_llm_cost_usd_total", **base) >= 0.002


@respx.mock
async def test_fallbacks_are_counted(make_client: Any) -> None:
    client, *_ = make_client()
    before = value("fa_llm_fallbacks_total", role="reasoning")
    respx.post(GROQ).mock(return_value=httpx.Response(503))
    respx.post(GEMINI).mock(return_value=ok())
    await chat(client)
    assert value("fa_llm_fallbacks_total", role="reasoning") == before + 1


async def test_guard_blocks_are_counted_by_reason() -> None:
    before = value("fa_guard_blocks_total", reason="advice")
    await run(deps(ScriptedLlm()), "Should I buy Apple stock right now?")
    assert value("fa_guard_blocks_total", reason="advice") == before + 1
