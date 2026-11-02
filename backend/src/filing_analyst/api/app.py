"""FastAPI application factory."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI
from mcp.server.transport_security import TransportSecuritySettings
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.sdk.trace.export import SpanExporter

from filing_analyst.agent import router as agent_router
from filing_analyst.api import health
from filing_analyst.api.body_limit import BodyLimitMiddleware
from filing_analyst.api.csrf import OriginCheckMiddleware
from filing_analyst.api.errors import install_error_handlers
from filing_analyst.api.middleware import RequestIdMiddleware
from filing_analyst.auth import api_keys_router
from filing_analyst.auth import router as auth_router
from filing_analyst.auth.principal import SESSION_COOKIES
from filing_analyst.config import Settings, get_settings
from filing_analyst.conversations import router as conversations_router
from filing_analyst.db.engine import make_engine, make_sessionmaker
from filing_analyst.evals import review_router
from filing_analyst.feedback import router as feedback_router
from filing_analyst.jobs import router as jobs_router
from filing_analyst.llm.client import build_llm_client
from filing_analyst.logging import configure_logging
from filing_analyst.mcp_server import ApiKeyAuth, build_mcp
from filing_analyst.memory import router as memory_router
from filing_analyst.metrics import MetricsMiddleware
from filing_analyst.notes import router as notes_router
from filing_analyst.notifications import router as notifications_router
from filing_analyst.teams import router as teams_router
from filing_analyst.telemetry import setup_telemetry


def create_app(
    settings: Settings | None = None, *, span_exporter: SpanExporter | None = None
) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level)
    provider = setup_telemetry(settings, exporter=span_exporter)
    app_engine = make_engine(settings.db_app_url.get_secret_value(), application_name="fa-api")
    # readiness has its own connection: a saturated app pool must not fail the probe (M11)
    probe_engine = make_engine(
        settings.db_app_url.get_secret_value(), pool_size=1, application_name="fa-probe"
    )
    sessionmaker = make_sessionmaker(app_engine)
    llm = build_llm_client(settings, sessionmaker)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        pool = None
        if settings.env != "test" and getattr(app.state, "agent_runner", None) is None:
            pool = await _start_agent(app, settings, sessionmaker, llm)
        async with app.state.mcp.session_manager.run():
            yield
        if pool is not None:
            await app.state.run_executor.stop()  # hands live runs back for another process
            await app.state.agent_deps.calc.aclose()
            await pool.close()
            await app.state.lease_engine.dispose()
        await llm.aclose()
        await app_engine.dispose()
        await probe_engine.dispose()

    app = FastAPI(title="Filing Analyst API", version="0.1.0", lifespan=lifespan)
    app.state.settings = settings
    app.state.app_engine = app_engine
    app.state.probe_engine = probe_engine
    app.state.sessionmaker = sessionmaker
    app.state.llm = llm  # used from M4 onwards
    install_error_handlers(app)
    app.add_middleware(RequestIdMiddleware)
    app.add_middleware(MetricsMiddleware)
    app.add_middleware(
        OriginCheckMiddleware,
        allowed_origins=settings.allowed_origins,
        cookie_names=SESSION_COOKIES,
    )
    # outermost: oversized bodies are refused before anything parses them (M10)
    app.add_middleware(
        BodyLimitMiddleware,
        default_max=settings.max_body_bytes,
        by_prefix={"/api/v1/notes": settings.max_upload_bytes},
    )
    app.include_router(health.router)
    app.include_router(health.metrics_router)
    app.include_router(auth_router.router)
    app.include_router(api_keys_router.router)
    app.include_router(notes_router.router)
    app.include_router(jobs_router.router)
    app.include_router(conversations_router.router)
    app.include_router(agent_router.router)
    app.include_router(teams_router.router)
    app.include_router(teams_router.team_router)
    app.include_router(notifications_router.router)
    app.include_router(feedback_router.router)
    app.include_router(review_router.router)
    app.include_router(memory_router.router)
    mcp = build_mcp(app)
    app.state.mcp = mcp
    mcp_http = mcp.streamable_http_app(
        streamable_http_path="/",
        stateless_http=True,  # each request carries its own team identity
        json_response=True,
        # authenticated by team API key; reached through the API's own host/proxy
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )
    app.mount("/mcp", ApiKeyAuth(mcp_http, app))
    FastAPIInstrumentor.instrument_app(
        app,
        tracer_provider=provider,
        excluded_urls="/health/.*,/metrics",  # probes: noise
    )
    return app


async def _start_agent(app: FastAPI, settings: Settings, sessionmaker: Any, llm: Any) -> Any:
    """Build the research agent once per process; mark runs orphaned by a crash resumable."""
    from psycopg.rows import dict_row
    from psycopg_pool import AsyncConnectionPool

    from filing_analyst.agent.executor import RunExecutor
    from filing_analyst.agent.factory import build_agent_deps
    from filing_analyst.agent.runner import AgentRunner, reset_connection
    from filing_analyst.sec.client import EdgarClient

    url = settings.db_app_url.get_secret_value().replace("postgresql+psycopg://", "postgresql://")
    # one connection per run being driven (its checkpointer holds it), plus a little slack;
    # the default (4) silently capped concurrent runs and made the 5th wait 30 s (M11)
    pool: AsyncConnectionPool[Any] = AsyncConnectionPool(
        url,
        min_size=2,
        max_size=settings.max_concurrent_runs + 2,
        timeout=10,
        kwargs={"autocommit": True, "row_factory": dict_row, "application_name": "fa-runs"},
        reset=reset_connection,
        open=False,
    )
    await pool.open()
    sec = (
        EdgarClient(
            settings.sec_user_agent, settings.sec_rate_limit_per_s, settings.data_dir / "sec"
        )
        if settings.sec_user_agent
        else None
    )
    deps = build_agent_deps(settings, sessionmaker, llm, sec)
    app.state.agent_deps = deps
    # claims and heartbeats on their own two connections (fa-leases), apart from the app pool
    lease_engine = make_engine(
        settings.db_app_url.get_secret_value(), pool_size=2, application_name="fa-leases"
    )
    app.state.lease_engine = lease_engine
    app.state.agent_runner = AgentRunner(
        deps,
        sessionmaker,
        pool,
        lease_s=settings.run_lease_s,
        lease_sm=make_sessionmaker(lease_engine),
    )
    executor = RunExecutor(app.state.agent_runner)
    executor.start()  # picks up runs whose process died, and parks old orphans
    app.state.run_executor = executor
    return pool
