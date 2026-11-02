"""LLM client resilience (roadmap M11 11.5): breakers per model that count only outages, a
token bucket per model, a provider kill switch, and runs that stay on one model."""

import asyncio
from typing import Any

import httpx
import pytest
import respx

from filing_analyst.llm.client import LlmClient
from filing_analyst.llm.config import LlmConfig
from filing_analyst.llm.provider import OpenAICompatProvider
from filing_analyst.llm.resilience import TokenBucket
from filing_analyst.llm.types import ChatRequest, ChatResponse, DataClass, Message
from tests.unit.llm.test_client import GEMINI, GROQ, REQ, Sleeps, chat, ok

GROQ_SMALL = GROQ  # same endpoint; the model is in the body


def client_for(cfg: LlmConfig, **kw: Any) -> tuple[LlmClient, Sleeps]:
    sleeps = Sleeps()
    providers = {n: OpenAICompatProvider(cfg.providers[n], "k") for n in ("groq", "gemini")}
    c = LlmClient(
        cfg, providers, cache=None, recorder=None, max_retry_wait_s=5, cache_enabled=False,
        sleep=sleeps, **kw,
    )  # fmt: skip
    return c, sleeps


@respx.mock
async def test_a_failing_model_doesnt_block_its_sibling(cfg: LlmConfig) -> None:
    c, _ = client_for(cfg)
    route = respx.post(GROQ)
    route.side_effect = lambda req: httpx.Response(503) if b'"big"' in req.content else ok()
    respx.post(GEMINI).mock(return_value=ok())
    for _ in range(3):  # groq/big: 2 attempts each -> 6 server errors, its breaker opens
        await chat(c)
    assert c._breaker("groq", "big").state == "open"
    fast = await c.chat(REQ, role="fast", data_class=DataClass.PUBLIC)
    assert (fast.provider, fast.model) == ("groq", "small")  # same provider, other model: open


@respx.mock
async def test_only_outages_trip_the_breaker(cfg: LlmConfig) -> None:
    c, _ = client_for(cfg)
    respx.post(GROQ).mock(return_value=httpx.Response(200, json={"choices": []}))  # malformed
    respx.post(GEMINI).mock(return_value=ok())
    for _ in range(4):
        await chat(c)
    assert c._breaker("groq", "big").state == "closed"


async def test_cancellation_is_neutral(cfg: LlmConfig) -> None:
    c, _ = client_for(cfg)

    async def cancelled(model: str, req: ChatRequest) -> ChatResponse:
        raise asyncio.CancelledError

    c._providers["groq"].chat = cancelled  # type: ignore[method-assign]
    for _ in range(6):
        with pytest.raises(asyncio.CancelledError):
            await chat(c)
    assert c._breaker("groq", "big").state == "closed"


def test_token_bucket_waits_and_listens_to_headers() -> None:
    now = [0.0]
    b = TokenBucket(requests_per_min=2, tokens_per_min=600, clock=lambda: now[0])
    assert b.wait_for(100) == 0 and (b.take(100) or True)
    assert b.wait_for(100) == 0 and (b.take(100) or True)
    assert b.wait_for(100) == pytest.approx(30.0)  # 2 requests/min: the next in 30 s
    now[0] = 30.0
    assert b.wait_for(100) == 0
    b.observe(remaining_requests=None, remaining_tokens=0, reset_tokens_s=12.0)
    assert b.wait_for(100) == pytest.approx(12.0, abs=0.5)  # the provider says: tokens out


@respx.mock
async def test_the_bucket_delays_a_call_instead_of_getting_429(cfg: LlmConfig) -> None:
    limited = cfg.model_copy(update={"limits": {"groq/big": {"requests_per_min": 1}}})
    c, sleeps = client_for(limited)
    respx.post(GROQ).mock(return_value=ok())
    await chat(c)
    await chat(c)
    assert sleeps and sleeps[0] == pytest.approx(60.0, abs=1)


@respx.mock
async def test_a_switched_off_provider_is_skipped(cfg: LlmConfig) -> None:
    async def off() -> set[str]:
        return {"groq"}

    c, _ = client_for(cfg, disabled_providers=off)
    groq = respx.post(GROQ).mock(return_value=ok())
    respx.post(GEMINI).mock(return_value=ok())
    r = await chat(c)
    assert r.provider == "gemini" and not groq.called


@respx.mock
async def test_a_run_stays_on_the_model_it_switched_to(cfg: LlmConfig) -> None:
    c, _ = client_for(cfg)
    groq = respx.post(GROQ)
    groq.side_effect = [ok(), httpx.Response(503), httpx.Response(503), ok()]
    respx.post(GEMINI).mock(return_value=ok())
    assert (await chat(c, request_id="run-1")).provider == "groq"
    assert (await chat(c, request_id="run-1")).provider == "gemini"  # groq failed: switched
    assert (await chat(c, request_id="run-1")).provider == "gemini"  # and stays there
    assert (await chat(c, request_id="run-2")).provider == "groq"  # another run starts fresh


def test_rate_limit_headers_are_parsed() -> None:
    from filing_analyst.llm.provider import parse_rate_limit

    info = parse_rate_limit(
        httpx.Headers(
            {
                "x-ratelimit-remaining-requests": "12",
                "x-ratelimit-remaining-tokens": "340",
                "x-ratelimit-reset-tokens": "1m6.5s",
            }
        )
    )
    assert info == (12, 340, 66.5)
    _ = Message


@respx.mock
async def test_a_quota_wait_past_the_cap_fails_over(cfg: LlmConfig) -> None:
    limited = cfg.model_copy(update={"limits": {"groq/big": {"requests_per_min": 0.1}}})
    c, sleeps = client_for(limited)
    respx.post(GROQ).mock(return_value=ok())
    respx.post(GEMINI).mock(return_value=ok())
    assert (await chat(c)).provider == "groq"
    assert (await chat(c)).provider == "gemini"  # next groq slot is 10 min away
    assert not sleeps


async def test_the_switch_reads_are_cached() -> None:
    from filing_analyst.llm.switches import ProviderSwitches

    now = [0.0]
    sw = ProviderSwitches(None, clock=lambda: now[0])  # type: ignore[arg-type]
    sw._read_at, sw._off = 0.0, {"groq"}
    assert await sw.disabled() == {"groq"}  # within the ttl: no query (sm is None)


def test_concurrent_reservations_queue_up() -> None:
    b = TokenBucket(requests_per_min=1, clock=lambda: 0.0)
    assert [b.reserve(10) for _ in range(3)] == [0, pytest.approx(60.0), pytest.approx(120.0)]


async def test_a_cancelled_quota_wait_releases_the_half_open_trial(cfg: LlmConfig) -> None:
    now = [0.0]
    limited = cfg.model_copy(update={"limits": {"groq/big": {"requests_per_min": 1}}})
    providers = {n: OpenAICompatProvider(limited.providers[n], "k") for n in ("groq", "gemini")}

    async def cancelled(s: float) -> None:
        raise asyncio.CancelledError

    c = LlmClient(
        limited, providers, cache=None, recorder=None, max_retry_wait_s=5, cache_enabled=False,
        sleep=cancelled, clock=lambda: now[0],
    )  # fmt: skip
    b = c._breaker("groq", "big")
    for _ in range(5):
        b.record_failure()
    now[0] = 61.0  # past the cooldown: the next call is the half-open trial
    route = limited.roles["reasoning"][0]
    c._bucket(route).take(1)  # type: ignore[union-attr]  # the quota is spent: the call waits
    with pytest.raises(asyncio.CancelledError):
        await chat(c)
    assert b.allow()  # the trial was released, the model isn't skipped forever
