"""OpenTelemetry tracing setup (vendor-neutral; OTLP export when configured)."""

from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SimpleSpanProcessor, SpanExporter
from opentelemetry.trace import Tracer

from filing_analyst.config import Settings

# Module-level provider instead of the process-global one, so tests (and multiple apps)
# can each own a provider without OTel's "override not allowed" global restriction.
_provider: TracerProvider | None = None


def setup_telemetry(settings: Settings, *, exporter: SpanExporter | None = None) -> TracerProvider:
    global _provider
    provider = TracerProvider(
        resource=Resource.create({"service.name": settings.otel_service_name})
    )
    if exporter is not None:
        provider.add_span_processor(SimpleSpanProcessor(exporter))
    elif settings.otel_exporter_otlp_endpoint:
        provider.add_span_processor(
            BatchSpanProcessor(OTLPSpanExporter(endpoint=settings.otel_exporter_otlp_endpoint))
        )
    _provider = provider
    return provider


def get_tracer(name: str) -> Tracer:
    if _provider is None:
        return trace.get_tracer(name)
    return _provider.get_tracer(name)
