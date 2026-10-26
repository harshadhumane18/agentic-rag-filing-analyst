"""FastAPI application factory."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.sdk.trace.export import SpanExporter

from filing_analyst.api import health
from filing_analyst.api.errors import install_error_handlers
from filing_analyst.api.middleware import RequestIdMiddleware
from filing_analyst.auth import api_keys_router
from filing_analyst.auth import router as auth_router
from filing_analyst.config import Settings, get_settings
from filing_analyst.db.engine import make_engine, make_sessionmaker
from filing_analyst.jobs import router as jobs_router
from filing_analyst.llm.client import build_llm_client
from filing_analyst.logging import configure_logging
from filing_analyst.notes import router as notes_router
from filing_analyst.telemetry import setup_telemetry


def create_app(
    settings: Settings | None = None, *, span_exporter: SpanExporter | None = None
) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level)
    provider = setup_telemetry(settings, exporter=span_exporter)
    app_engine = make_engine(settings.db_app_url.get_secret_value())
    sessionmaker = make_sessionmaker(app_engine)
    llm = build_llm_client(settings, sessionmaker)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        await llm.aclose()
        await app_engine.dispose()

    app = FastAPI(title="Filing Analyst API", version="0.1.0", lifespan=lifespan)
    app.state.settings = settings
    app.state.app_engine = app_engine
    app.state.sessionmaker = sessionmaker
    app.state.llm = llm  # used from M4 onwards
    install_error_handlers(app)
    app.add_middleware(RequestIdMiddleware)
    app.include_router(health.router)
    app.include_router(auth_router.router)
    app.include_router(api_keys_router.router)
    app.include_router(notes_router.router)
    app.include_router(jobs_router.router)
    FastAPIInstrumentor.instrument_app(app, tracer_provider=provider)
    return app
