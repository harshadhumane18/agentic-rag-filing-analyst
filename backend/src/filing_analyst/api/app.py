"""FastAPI application factory."""

from fastapi import FastAPI

from filing_analyst.api import health
from filing_analyst.api.errors import install_error_handlers
from filing_analyst.api.middleware import RequestIdMiddleware
from filing_analyst.config import Settings, get_settings
from filing_analyst.logging import configure_logging


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level)
    app = FastAPI(title="Filing Analyst API", version="0.1.0")
    app.state.settings = settings
    install_error_handlers(app)
    app.add_middleware(RequestIdMiddleware)
    app.include_router(health.router)
    return app
