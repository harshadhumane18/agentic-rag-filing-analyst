"""LlmClient: the single entry point for every LLM call (routing, retries, fallback, cache,
accounting, GenAI spans). See ADR-0003."""

import asyncio
import logging
import os
import time
from collections import OrderedDict
from collections.abc import Awaitable, Callable, Mapping
from decimal import Decimal
from typing import Protocol
from uuid import UUID

import httpx
from opentelemetry.trace import Span, StatusCode
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from filing_analyst.config import Settings
from filing_analyst.llm.accounting import CallRecord, CallRecorder, cost_usd
from filing_analyst.llm.cache import LlmCache, cache_key
from filing_analyst.llm.config import (
    Limit,
    LlmConfig,
    RouteConfig,
    available_providers,
    load_llm_config,
)
from filing_analyst.llm.errors import (
    RETRYABLE,
    AllProvidersFailedError,
    ErrorKind,
    NoAllowedProviderError,
    PinnedRouteUnavailableError,
    ProviderError,
)
from filing_analyst.llm.provider import OpenAICompatProvider
from filing_analyst.llm.resilience import (
    CircuitBreaker,
    TokenBucket,
    backoff_delay,
    throttle_delay,
)
from filing_analyst.llm.routing import resolve_routes
from filing_analyst.llm.switches import ProviderSwitches
from filing_analyst.llm.types import ChatRequest, ChatResponse, DataClass
from filing_analyst.metrics import LLM_FALLBACKS, LLM_SWITCHES, observe_llm
from filing_analyst.telemetry import get_tracer

log = logging.getLogger(__name__)

# Only these say the model is down; a 429, a malformed reply or a cancelled call do not (M11).
OUTAGES = frozenset({ErrorKind.SERVER, ErrorKind.TIMEOUT, ErrorKind.CONNECTION})
# waited out with growing waits (throttle_delay) when the provider sends no Retry-After
THROTTLES = frozenset({ErrorKind.RATE_LIMITED, ErrorKind.TIMEOUT})
_STICKY_MAX = 4096  # runs remembered for model stickiness
MAX_QUOTA_WAIT_S = 120.0  # past this, a model's own quota sends the call to the next route


class ResponseCache(Protocol):
    async def get(self, key: str) -> ChatResponse | None: ...
    async def put(self, key: str, resp: ChatResponse) -> None: ...


class Recorder(Protocol):
    async def record(self, rec: CallRecord) -> None: ...


class LlmClient:
    def __init__(
        self,
        cfg: LlmConfig,
        providers: Mapping[str, OpenAICompatProvider],
        *,
        cache: ResponseCache | None,
        recorder: Recorder | None,
        max_retry_wait_s: float,
        cache_enabled: bool,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        clock: Callable[[], float] = time.monotonic,
        disabled_providers: Callable[[], Awaitable[set[str]]] | None = None,
    ) -> None:
        self._cfg, self._providers = cfg, dict(providers)
        self._cache, self._recorder = cache, recorder
        self._max_wait, self._cache_enabled = max_retry_wait_s, cache_enabled
        self._sleep, self._clock = sleep, clock
        self._disabled = disabled_providers
        self._breakers: dict[tuple[str, str], CircuitBreaker] = {}
        self._buckets: dict[str, TokenBucket | None] = {}
        # (request_id, role) -> the route a run switched to; it stays there for the rest of
        # the run, so one answer isn't stitched together from two models
        self._sticky: OrderedDict[tuple[str, str], RouteConfig] = OrderedDict()

    def _breaker(self, provider: str, model: str) -> CircuitBreaker:
        """One per (provider, model): a failing model doesn't take its siblings down with it."""
        b = self._breakers.get((provider, model))
        if b is None:
            b = self._breakers[(provider, model)] = CircuitBreaker(clock=self._clock)
        return b

    def _bucket(self, route: RouteConfig) -> TokenBucket | None:
        key = f"{route.provider}/{route.model}"
        if key not in self._buckets:
            raw = self._cfg.limits.get(key)
            lim = Limit.model_validate(raw) if raw is not None else None
            self._buckets[key] = (
                TokenBucket(lim.requests_per_min, lim.tokens_per_min, clock=self._clock)
                if lim and (lim.requests_per_min or lim.tokens_per_min)
                else None
            )
        return self._buckets[key]

    async def _switched_off(self) -> set[str]:
        if self._disabled is None:
            return set()
        try:
            return await self._disabled()
        except Exception:  # the switch is an operator tool; its outage must not stop answers
            log.warning("could not read the LLM provider kill switch", exc_info=True)
            return set()

    async def aclose(self) -> None:
        for p in self._providers.values():
            await p.aclose()

    async def health(self) -> tuple[dict[str, str], set[str]]:
        """Each configured route's breaker state ("closed", "open", "half_open", or
        "unconfigured" without an API key), and the providers switched off, for /health/deps."""
        routes = {(r.provider, r.model) for rs in self._cfg.roles.values() for r in rs}
        states: dict[str, str] = {}
        for p, m in sorted(routes):
            b = self._breakers.get((p, m))
            states[f"{p}/{m}"] = (
                b.state if b else "closed" if p in self._providers else "unconfigured"
            )
        return states, await self._switched_off()

    async def chat(
        self,
        req: ChatRequest,
        *,
        role: str,
        data_class: DataClass,
        tenant_id: UUID | None = None,
        request_id: str | None = None,
        pin: RouteConfig | None = None,
    ) -> ChatResponse:
        if pin is not None:
            allowed = resolve_routes(self._cfg, role, data_class, set(self._providers))
            if (
                pin.provider not in {r.provider for r in allowed}
                or pin.provider not in self._providers
            ):
                raise NoAllowedProviderError(role, data_class)
            routes = [pin]
        else:
            routes = resolve_routes(self._cfg, role, data_class, set(self._providers))
        off = await self._switched_off()
        routes = [r for r in routes if r.provider not in off]
        natural = routes[0] if routes else None
        sticky_key = (request_id, role) if request_id and pin is None else None
        stuck = self._sticky.get(sticky_key) if sticky_key else None
        if stuck is not None and stuck in routes:
            routes = [stuck, *(r for r in routes if r != stuck)]
        use_cache = (
            data_class is DataClass.PUBLIC and self._cache_enabled and self._cache is not None
        )
        attempts: list[tuple[str, str, ErrorKind | None]] = []

        def rec(
            route: RouteConfig,
            status: str,
            attempt: int,
            *,
            kind: ErrorKind | None = None,
            resp: ChatResponse | None = None,
            latency_ms: int = 0,
            cost: Decimal | None = None,
        ) -> CallRecord:
            usage = resp.usage if resp else None
            return CallRecord(
                request_id=request_id,
                tenant_id=tenant_id,
                role=role,
                provider=route.provider,
                model=route.model,
                data_class=data_class,
                status=status,  # type: ignore[arg-type]
                error_kind=kind,
                attempt=attempt,
                input_tokens=usage.input_tokens if usage else None,
                output_tokens=usage.output_tokens if usage else None,
                latency_ms=resp.latency_ms if resp else latency_ms,
                cost_usd=cost,
            )

        for route in routes:
            key = cache_key(route.provider, route.model, req) if use_cache else None
            if key is not None:
                hit = await self._cache_get(key)
                if hit is not None:
                    with self._span(route, role, data_class) as span:
                        span.set_attribute("fa.cache_hit", True)
                    await self._record(rec(route, "cache_hit", 0, resp=hit, cost=Decimal(0)))
                    return hit

            breaker = self._breaker(route.provider, route.model)
            if not breaker.allow():
                attempts.append((route.provider, route.model, None))
                await self._record(rec(route, "error", 0))
                continue

            max_attempts = self._cfg.providers[route.provider].max_attempts
            for attempt in range(max_attempts):
                if attempt > 0 and not breaker.allow():
                    break
                bucket = self._bucket(route)
                if bucket is not None:
                    need = _estimate_tokens(req)
                    if bucket.wait_for(need) > MAX_QUOTA_WAIT_S:
                        breaker.record_neutral()  # release a half-open trial we won't use
                        attempts.append((route.provider, route.model, ErrorKind.RATE_LIMITED))
                        await self._record(
                            rec(route, "error", attempt, kind=ErrorKind.RATE_LIMITED)
                        )
                        break
                    # reserve before waiting: concurrent callers queue behind each other
                    # instead of all waking up to the same refill
                    wait = bucket.reserve(need)
                    if wait > 0:  # the quota says not yet: wait our turn rather than draw a 429
                        try:
                            await self._sleep(wait)
                        except BaseException:  # cancelled while waiting (deadline, drain)
                            breaker.record_neutral()
                            raise
                started = time.perf_counter()
                with self._span(route, role, data_class) as span:
                    span.set_attribute("fa.cache_hit", False)
                    try:
                        resp = await self._providers[route.provider].chat(route.model, req)
                    except BaseException as exc:
                        if not isinstance(exc, ProviderError):
                            # Cancellation or a bug of ours: not the model's fault, but still
                            # release a half-open trial, or the model would be skipped forever.
                            breaker.record_neutral()
                            raise

                        span.set_attribute("error.type", exc.kind.value)
                        span.set_status(StatusCode.ERROR)
                        error: ProviderError | None = exc
                    else:
                        error = None
                        if resp.usage is not None:
                            span.set_attribute("gen_ai.usage.input_tokens", resp.usage.input_tokens)
                            span.set_attribute(
                                "gen_ai.usage.output_tokens", resp.usage.output_tokens
                            )

                if error is None:
                    breaker.record_success()
                    if bucket is not None and resp.rate_limit is not None:
                        bucket.observe(*resp.rate_limit)
                    if sticky_key is not None:
                        self._stick(sticky_key, route, natural, stuck, role)
                    cost = cost_usd(self._cfg.prices, route.provider, route.model, resp.usage)
                    await self._record(rec(route, "ok", attempt, resp=resp, cost=cost))
                    if route != natural:
                        LLM_FALLBACKS.labels(role).inc()
                    if key is not None:
                        await self._cache_put(key, resp)
                    return resp

                if error.kind in OUTAGES:
                    breaker.record_failure()
                else:  # 429s are handled by backoff; bad output is the request's problem
                    breaker.record_neutral()
                attempts.append((route.provider, route.model, error.kind))
                await self._record(
                    rec(
                        route,
                        "error",
                        attempt,
                        kind=error.kind,
                        latency_ms=int((time.perf_counter() - started) * 1000),
                    )
                )
                if error.kind is ErrorKind.BAD_REQUEST:
                    raise error
                if error.kind not in RETRYABLE or attempt == max_attempts - 1:
                    break
                if error.retry_after_s is not None:
                    wait = error.retry_after_s
                elif error.kind in THROTTLES:
                    wait = throttle_delay(attempt)
                else:
                    wait = backoff_delay(attempt)
                if wait > self._max_wait:
                    break
                await self._sleep(wait)

        if pin is not None:
            raise PinnedRouteUnavailableError(attempts)
        raise AllProvidersFailedError(attempts)

    def _stick(
        self,
        key: tuple[str, str],
        route: RouteConfig,
        natural: RouteConfig | None,
        stuck: RouteConfig | None,
        role: str,
    ) -> None:
        if route == natural:
            self._sticky.pop(key, None)
            return
        if route != stuck:
            LLM_SWITCHES.labels(role).inc()
            log.info(
                "run %s (%s) switched to %s/%s; it stays there",
                key[0],
                role,
                route.provider,
                route.model,
            )
        self._sticky[key] = route
        self._sticky.move_to_end(key)
        while len(self._sticky) > _STICKY_MAX:
            self._sticky.popitem(last=False)

    def _span(self, route: RouteConfig, role: str, data_class: DataClass) -> "_SpanCtx":
        return _SpanCtx(route, role, data_class)

    async def _cache_get(self, key: str) -> ChatResponse | None:
        try:
            return await self._cache.get(key) if self._cache else None
        except Exception:  # a cache outage is a miss, never a failed request
            log.warning("LLM cache read failed; treating as miss", exc_info=True)
            return None

    async def _cache_put(self, key: str, resp: ChatResponse) -> None:
        try:
            if self._cache:
                await self._cache.put(key, resp)
        except Exception:
            log.warning("LLM cache write failed; returning the response anyway", exc_info=True)

    async def _record(self, record: CallRecord) -> None:
        observe_llm(record)
        if self._recorder is None:
            return
        try:
            await self._recorder.record(record)
        except Exception:  # accounting must never break a user request
            log.warning("failed to record LLM call accounting", exc_info=True)


def _estimate_tokens(req: ChatRequest) -> int:
    """Rough prompt + reply size for the token bucket (~4 characters a token)."""
    chars = sum(len(m.content or "") for m in req.messages)
    return chars // 4 + (req.max_tokens or 512)


class _SpanCtx:
    """GenAI-convention span per provider attempt. Never carries prompt or response content."""

    def __init__(self, route: RouteConfig, role: str, data_class: DataClass) -> None:
        self._cm = get_tracer("filing_analyst.llm").start_as_current_span(
            f"chat {route.model}",
            attributes={
                "gen_ai.operation.name": "chat",
                "gen_ai.system": route.provider,
                "gen_ai.request.model": route.model,
                "fa.role": role,
                "fa.data_class": data_class.value,
            },
        )

    def __enter__(self) -> Span:
        return self._cm.__enter__()

    def __exit__(self, *exc: object) -> None:
        self._cm.__exit__(*exc)  # type: ignore[arg-type]


def build_llm_client(
    settings: Settings,
    sm: async_sessionmaker[AsyncSession],
    *,
    env: Mapping[str, str] = os.environ,
    transport: httpx.AsyncBaseTransport | None = None,
) -> LlmClient:
    cfg = load_llm_config(settings.llm_config_path)
    available = available_providers(cfg, env)
    for name in sorted(set(cfg.providers) - available):
        log.warning("LLM provider %s unavailable (no API key configured); skipping", name)
    providers = {
        name: OpenAICompatProvider(
            cfg.providers[name],
            env.get(cfg.providers[name].api_key_env or "") or None,
            transport=transport,
        )
        for name in sorted(available)
    }
    return LlmClient(
        cfg,
        providers,
        cache=LlmCache(sm),
        recorder=CallRecorder(sm),
        max_retry_wait_s=settings.llm_max_retry_wait_s,
        cache_enabled=settings.llm_cache_enabled,
        disabled_providers=ProviderSwitches(sm).disabled,
    )
