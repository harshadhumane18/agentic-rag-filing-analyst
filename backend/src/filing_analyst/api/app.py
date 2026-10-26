"""FastAPI application factory."""

from fastapi import FastAPI
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.sdk.trace.export import SpanExporter

from filing_analyst.api import health
from filing_analyst.api.errors import install_error_handlers
from filing_analyst.api.middleware import RequestIdMiddleware
from filing_analyst.config import Settings, get_settings
from filing_analyst.logging import configure_logging
from filing_analyst.telemetry import setup_telemetry


def create_app(
    settings: Settings | None = None, *, span_exporter: SpanExporter | None = None
) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level)
    provider = setup_telemetry(settings, exporter=span_exporter)
    app = FastAPI(title="Filing Analyst API", version="0.1.0")
    app.state.settings = settings
    install_error_handlers(app)
    app.add_middleware(RequestIdMiddleware)
    app.include_router(health.router)
    FastAPIInstrumentor.instrument_app(app, tracer_provider=provider)
    return app
