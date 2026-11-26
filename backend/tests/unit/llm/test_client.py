import asyncio
from collections.abc import Callable
from typing import Any

import httpx
import pytest
import respx
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from filing_analyst.llm.accounting import CallRecord
from filing_analyst.llm.client import LlmClient
from filing_analyst.llm.config import LlmConfig
from filing_analyst.llm.errors import (
    AllProvidersFailedError,
    ErrorKind,
    NoAllowedProviderError,
    ProviderError,
)
from filing_analyst.llm.provider import OpenAICompatProvider
from filing_analyst.llm.types import ChatRequest, ChatResponse, DataClass, Message
from filing_analyst.telemetry import setup_telemetry
from tests.helpers import test_settings
from tests.unit.llm.conftest import text_body

GROQ = "https://groq.test/openai/v1/chat/completions"
GEMINI = "https://gemini.test/v1beta/openai/chat/completions"
SECRET_PROMPT = "the quarterly margin secret 4242"
REQ = ChatRequest(messages=[Message(role="user", content=SECRET_PROMPT)])


class FakeCache:
    def __init__(self) -> None:
        self.store: dict[str, ChatResponse] = {}
        self.puts = 0

    async def get(self, key: str) -> ChatResponse | None:
        hit = self.store.get(key)
        return hit.model_copy(update={"cached": True}) if hit else None

    async def put(self, key: str, resp: ChatResponse) -> None:
        self.puts += 1
        self.store[key] = resp


class FakeRecorder:
    def __init__(self, fail: bool = False) -> None:
        self.calls: list[CallRecord] = []
        self.fail = fail

    async def record(self, rec: CallRecord) -> None:
        if self.fail:
            raise RuntimeError("db down")
        self.calls.append(rec)


class Sleeps(list[float]):
    async def __call__(self, s: float) -> None:
        self.append(s)


@pytest.fixture
def make_client(cfg: LlmConfig) -> Callable[..., tuple[LlmClient, FakeCache, FakeRecorder, Sleeps]]:
    def factory(
        max_retry_wait_s: float = 5.0,
        recorder: FakeRecorder | None = None,
        cache_enabled: bool = True,
    ) -> tuple[LlmClient, FakeCache, FakeRecorder, Sleeps]:
        cache, rec, sleeps = FakeCache(), recorder or FakeRecorder(), Sleeps()
        providers = {n: OpenAICompatProvider(cfg.providers[n], "k") for n in ("groq", "gemini")}
        client = LlmClient(
            cfg,
            providers,
            cache=cache,
            recorder=rec,  # type: ignore[arg-type]
            max_retry_wait_s=max_retry_wait_s,
            cache_enabled=cache_enabled,
            sleep=sleeps,
        )
        return client, cache, rec, sleeps

    return factory


def ok(content: str = "hi") -> httpx.Response:
    return httpx.Response(200, json=text_body(content))


async def chat(c: LlmClient, dc: DataClass = DataClass.PUBLIC, **kw: Any) -> ChatResponse:
    return await c.chat(REQ, role="reasoning", data_class=dc, **kw)


@respx.mock
async def test_falls_back_when_first_provider_fails(make_client: Any) -> None:
    client, _, rec, sleeps = make_client()
    respx.post(GROQ).mock(return_value=httpx.Response(503))
    respx.post(GEMINI).mock(return_value=ok())
    r = await chat(client)
    assert (r.provider, r.content) == ("gemini", "hi")
    assert [(c.provider, c.status, c.error_kind) for c in rec.calls] == [
        ("groq", "error", ErrorKind.SERVER),
        ("groq", "error", ErrorKind.SERVER),
        ("gemini", "ok", None),
    ]
    assert len(sleeps) == 1 and 0 <= sleeps[0] <= 0.5


@respx.mock
async def test_records_tokens_cost_and_tenant(make_client: Any) -> None:
    client, _, rec, _ = make_client()
    respx.post(GROQ).mock(return_value=ok())
    await chat(client, request_id="req-1")
    c = rec.calls[0]
    assert (c.input_tokens, c.output_tokens, c.request_id, c.role, c.data_class) == (
        5,
        1,
        "req-1",
        "reasoning",
        DataClass.PUBLIC,
    )
    assert c.cost_usd is not None  # groq/big has a price in the test config


@respx.mock
async def test_private_never_touches_gemini(make_client: Any) -> None:
    client, *_ = make_client()
    respx.post(GROQ).mock(return_value=httpx.Response(503))
    gem = respx.post(GEMINI).mock(return_value=ok())
    with pytest.raises(AllProvidersFailedError):
        await chat(client, DataClass.PRIVATE)
    assert gem.call_count == 0


async def test_private_with_no_allowed_provider_raises(cfg: LlmConfig) -> None:
    client = LlmClient(
        cfg,
        {"gemini": OpenAICompatProvider(cfg.providers["gemini"], "k")},
        cache=None,
        recorder=None,
        max_retry_wait_s=5,
        cache_enabled=False,
    )
    with pytest.raises(NoAllowedProviderError):
        await chat(client, DataClass.PRIVATE)


@respx.mock
async def test_retry_after_beyond_max_wait_falls_back_without_sleeping(make_client: Any) -> None:
    client, _, _, sleeps = make_client(max_retry_wait_s=5)
    groq = respx.post(GROQ).mock(return_value=httpx.Response(429, headers={"Retry-After": "120"}))
    respx.post(GEMINI).mock(return_value=ok())
    assert (await chat(client)).provider == "gemini"
    assert sleeps == [] and groq.call_count == 1


@respx.mock
async def test_retry_after_within_max_wait_is_honoured(make_client: Any) -> None:
    client, _, _, sleeps = make_client(max_retry_wait_s=5)
    respx.post(GROQ).mock(side_effect=[httpx.Response(429, headers={"Retry-After": "2"}), ok()])
    assert (await chat(client)).provider == "groq"
    assert sleeps == [2.0]


@respx.mock
async def test_a_429_without_retry_after_waits_longer_each_time(make_client: Any) -> None:
    client, _, _, sleeps = make_client(max_retry_wait_s=65)
    respx.post(GROQ).mock(side_effect=[httpx.Response(429), ok()])
    assert (await chat(client)).provider == "groq"
    assert len(sleeps) == 1 and 1.0 <= sleeps[0] <= 2.0  # throttle_delay(0), not 0-0.5 s


@respx.mock
async def test_a_timeout_waits_like_a_429(make_client: Any) -> None:
    client, _, _, sleeps = make_client(max_retry_wait_s=65)
    respx.post(GROQ).mock(side_effect=[httpx.ReadTimeout("slow"), ok()])
    assert (await chat(client)).provider == "groq"
    assert len(sleeps) == 1 and 1.0 <= sleeps[0] <= 2.0


@respx.mock
async def test_bad_request_raises_without_fallback(make_client: Any) -> None:
    client, *_ = make_client()
    respx.post(GROQ).mock(return_value=httpx.Response(400, json={"error": "bad"}))
    gem = respx.post(GEMINI).mock(return_value=ok())
    with pytest.raises(ProviderError) as e:
        await chat(client)
    assert e.value.kind == ErrorKind.BAD_REQUEST and gem.call_count == 0


@respx.mock
async def test_auth_error_falls_back_without_retry(make_client: Any) -> None:
    client, *_ = make_client()
    groq = respx.post(GROQ).mock(return_value=httpx.Response(401))
    respx.post(GEMINI).mock(return_value=ok())
    assert (await chat(client)).provider == "gemini"
    assert groq.call_count == 1


@respx.mock
async def test_open_breaker_skips_provider(make_client: Any) -> None:
    client, _, rec, _ = make_client()
    groq = respx.post(GROQ).mock(return_value=httpx.Response(503))
    respx.post(GEMINI).mock(return_value=ok())
    for _ in range(3):  # 2 attempts each -> 6 consecutive failures >= threshold 5
        await chat(client)
    before = groq.call_count
    await chat(client)
    assert groq.call_count == before
    assert (rec.calls[-2].provider, rec.calls[-2].status, rec.calls[-2].error_kind) == (
        "groq",
        "error",
        None,
    )


@respx.mock
async def test_public_cache_hit_skips_http(make_client: Any) -> None:
    client, _, rec, _ = make_client()
    groq = respx.post(GROQ).mock(return_value=ok())
    first, second = await chat(client), await chat(client)
    assert (first.cached, second.cached, groq.call_count) == (False, True, 1)
    assert rec.calls[-1].status == "cache_hit"


@respx.mock
async def test_private_requests_never_cached(make_client: Any) -> None:
    client, cache, _, _ = make_client()
    groq = respx.post(GROQ).mock(return_value=ok())
    await chat(client, DataClass.PRIVATE)
    await chat(client, DataClass.PRIVATE)
    assert groq.call_count == 2 and cache.puts == 0


@respx.mock
async def test_cache_disabled_setting_respected(make_client: Any) -> None:
    client, cache, _, _ = make_client(cache_enabled=False)
    groq = respx.post(GROQ).mock(return_value=ok())
    await chat(client)
    await chat(client)
    assert groq.call_count == 2 and cache.puts == 0


@respx.mock
async def test_all_fail_reports_attempts(make_client: Any) -> None:
    client, *_ = make_client()
    respx.post(GROQ).mock(return_value=httpx.Response(503))
    respx.post(GEMINI).mock(side_effect=httpx.ConnectError("down"))
    with pytest.raises(AllProvidersFailedError) as e:
        await chat(client)
    assert e.value.attempts == [
        ("groq", "big", ErrorKind.SERVER),
        ("groq", "big", ErrorKind.SERVER),
        ("gemini", "flash", ErrorKind.CONNECTION),
        ("gemini", "flash", ErrorKind.CONNECTION),
    ]


@respx.mock
async def test_recorder_failure_does_not_break_chat(make_client: Any) -> None:
    client, *_ = make_client(recorder=FakeRecorder(fail=True))
    respx.post(GROQ).mock(return_value=ok())
    assert (await chat(client)).content == "hi"


@respx.mock
async def test_spans_have_genai_attributes_and_no_content(make_client: Any) -> None:
    exp = InMemorySpanExporter()
    setup_telemetry(test_settings(), exporter=exp)
    client, *_ = make_client()
    respx.post(GROQ).mock(return_value=ok("the answer"))
    await chat(client)
    (span,) = exp.get_finished_spans()
    a = dict(span.attributes or {})
    assert span.name == "chat big"
    assert (a["gen_ai.operation.name"], a["gen_ai.system"], a["gen_ai.request.model"]) == (
        "chat",
        "groq",
        "big",
    )
    assert (a["gen_ai.usage.input_tokens"], a["gen_ai.usage.output_tokens"]) == (5, 1)
    assert (a["fa.data_class"], a["fa.role"], a["fa.cache_hit"]) == ("public", "reasoning", False)
    assert not any(SECRET_PROMPT in str(v) or "the answer" in str(v) for v in a.values())


class BoomCache(FakeCache):
    def __init__(self, fail_get: bool, fail_put: bool) -> None:
        super().__init__()
        self.fail_get, self.fail_put = fail_get, fail_put

    async def get(self, key: str) -> ChatResponse | None:
        if self.fail_get:
            raise RuntimeError("cache db down")
        return await super().get(key)

    async def put(self, key: str, resp: ChatResponse) -> None:
        if self.fail_put:
            raise RuntimeError("cache db down")
        await super().put(key, resp)


@pytest.mark.parametrize(("fail_get", "fail_put"), [(True, False), (False, True)])
@respx.mock
async def test_cache_failures_never_break_chat(
    cfg: LlmConfig, fail_get: bool, fail_put: bool
) -> None:  # review I3
    providers = {"groq": OpenAICompatProvider(cfg.providers["groq"], "k")}
    client = LlmClient(
        cfg,
        providers,
        cache=BoomCache(fail_get, fail_put),
        recorder=None,
        max_retry_wait_s=5,
        cache_enabled=True,
    )
    respx.post(GROQ).mock(return_value=ok())
    assert (await chat(client)).content == "hi"


@pytest.mark.parametrize("exc", [RuntimeError("unexpected"), asyncio.CancelledError()])
async def test_breaker_trial_released_when_call_ends_unexpectedly(
    cfg: LlmConfig, exc: BaseException
) -> None:  # review I1
    now = [0.0]
    groq = OpenAICompatProvider(cfg.providers["groq"], "k")
    client = LlmClient(
        cfg,
        {"groq": groq},
        cache=None,
        recorder=None,
        max_retry_wait_s=5,
        cache_enabled=False,
        sleep=Sleeps(),
        clock=lambda: now[0],
    )
    breaker = client._breaker("groq", "big")
    for _ in range(5):
        breaker.record_failure()
    now[0] = 61.0  # half-open: next call is the single trial

    async def explode(model: str, req: ChatRequest) -> ChatResponse:
        raise exc

    groq.chat = explode  # type: ignore[method-assign]
    with pytest.raises(type(exc)):
        await chat(client)
    now[0] = 200.0
    assert breaker.allow(), "trial must be released so the provider can recover"


@pytest.mark.parametrize("status", [404, 413])
@respx.mock
async def test_unsupported_falls_back(make_client: Any, status: int) -> None:  # review I6
    client, *_ = make_client()
    groq = respx.post(GROQ).mock(return_value=httpx.Response(status, json={"error": {}}))
    respx.post(GEMINI).mock(return_value=ok())
    assert (await chat(client)).provider == "gemini"
    assert groq.call_count == 1


@respx.mock
async def test_pinned_route_never_falls_back(make_client: Any) -> None:
    from filing_analyst.llm.config import RouteConfig
    from filing_analyst.llm.errors import PinnedRouteUnavailableError

    client, *_ = make_client()
    respx.post(GROQ).mock(return_value=httpx.Response(503))
    gem = respx.post(GEMINI).mock(return_value=ok())
    with pytest.raises(PinnedRouteUnavailableError):
        await client.chat(
            REQ,
            role="reasoning",
            data_class=DataClass.PUBLIC,
            pin=RouteConfig(provider="groq", model="big"),
        )
    assert gem.call_count == 0


@respx.mock
async def test_pinned_route_must_allow_private(make_client: Any) -> None:
    from filing_analyst.llm.config import RouteConfig

    client, *_ = make_client()
    with pytest.raises(NoAllowedProviderError):
        await client.chat(
            REQ,
            role="reasoning",
            data_class=DataClass.PRIVATE,
            pin=RouteConfig(provider="gemini", model="flash"),
        )


@respx.mock
async def test_rate_limits_do_not_open_the_breaker(make_client: Any) -> None:
    # A 429 means "slow down", not "broken": a burst of them on a tight free-tier budget must
    # not make the client treat the provider as down (that paused pinned eval runs).
    client, *_ = make_client()
    throttled = httpx.Response(429, headers={"Retry-After": "1"})
    groq = respx.post(GROQ).mock(side_effect=[throttled] * 6 + [ok()])
    respx.post(GEMINI).mock(return_value=ok())
    for _ in range(3):  # 2 attempts each: 6 consecutive 429s (breaker threshold is 5)
        assert (await chat(client)).provider == "gemini"
    assert (await chat(client)).provider == "groq"  # still tried: the breaker stayed closed
    assert groq.call_count == 7
