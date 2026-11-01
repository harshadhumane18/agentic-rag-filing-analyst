"""LlmClient: the single entry point for every LLM call (routing, retries, fallback, cache,
accounting, GenAI spans). See ADR-0003."""

import asyncio
import logging
import os
import time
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
from filing_analyst.llm.config import LlmConfig, RouteConfig, available_providers, load_llm_config
from filing_analyst.llm.errors import (
    RETRYABLE,
    AllProvidersFailedError,
    ErrorKind,
    NoAllowedProviderError,
    PinnedRouteUnavailableError,
    ProviderError,
)
from filing_analyst.llm.provider import OpenAICompatProvider
from filing_analyst.llm.resilience import CircuitBreaker, backoff_delay
from filing_analyst.llm.routing import resolve_routes
from filing_analyst.llm.types import ChatRequest, ChatResponse, DataClass
from filing_analyst.metrics import LLM_FALLBACKS, observe_llm
from filing_analyst.telemetry import get_tracer

log = logging.getLogger(__name__)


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
    ) -> None:
        self._cfg, self._providers = cfg, dict(providers)
        self._cache, self._recorder = cache, recorder
        self._max_wait, self._cache_enabled = max_retry_wait_s, cache_enabled
        self._sleep = sleep
        self._breakers = {name: CircuitBreaker(clock=clock) for name in self._providers}

    async def aclose(self) -> None:
        for p in self._providers.values():
            await p.aclose()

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

            breaker = self._breakers[route.provider]
            if not breaker.allow():
                attempts.append((route.provider, route.model, None))
                await self._record(rec(route, "error", 0))
                continue

            max_attempts = self._cfg.providers[route.provider].max_attempts
            for attempt in range(max_attempts):
                if attempt > 0 and not breaker.allow():
                    break
                started = time.perf_counter()
                with self._span(route, role, data_class) as span:
                    span.set_attribute("fa.cache_hit", False)
                    try:
                        resp = await self._providers[route.provider].chat(route.model, req)
                    except BaseException as exc:
                        if not isinstance(exc, ProviderError):
                            # Unexpected error or cancellation: still release the breaker's
                            # half-open trial, or the provider would be skipped forever.
                            breaker.record_failure()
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
                    cost = cost_usd(self._cfg.prices, route.provider, route.model, resp.usage)
                    await self._record(rec(route, "ok", attempt, resp=resp, cost=cost))
                    if route is not routes[0]:
                        LLM_FALLBACKS.labels(role).inc()
                    if key is not None:
                        await self._cache_put(key, resp)
                    return resp

                if error.kind is ErrorKind.RATE_LIMITED:
                    breaker.record_throttled()  # backoff handles 429s; they aren't outages
                else:
                    breaker.record_failure()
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
                wait = (
                    error.retry_after_s
                    if error.retry_after_s is not None
                    else backoff_delay(attempt)
                )
                if wait > self._max_wait:
                    break
                await self._sleep(wait)

        if pin is not None:
            raise PinnedRouteUnavailableError(attempts)
        raise AllProvidersFailedError(attempts)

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
    )
