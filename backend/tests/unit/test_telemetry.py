import json
import logging

import pytest
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import SpanKind

from filing_analyst.api.app import create_app
from filing_analyst.logging import configure_logging
from filing_analyst.telemetry import get_tracer, setup_telemetry
from tests.helpers import client_for, test_settings


async def test_request_creates_server_span() -> None:
    exp = InMemorySpanExporter()
    app = create_app(test_settings(), span_exporter=exp)
    async with client_for(app) as c:
        await c.get("/health/live")  # probes are excluded: they'd drown the traces
        assert exp.get_finished_spans() == ()
        await c.get("/api/v1/auth/me")
    spans = exp.get_finished_spans()
    assert any(
        s.kind == SpanKind.SERVER and s.name.startswith("GET /api/v1/auth/me") for s in spans
    )
    assert all(s.resource.attributes["service.name"] == "filing-analyst-api" for s in spans)


def test_log_line_has_trace_id(capsys: pytest.CaptureFixture[str]) -> None:
    setup_telemetry(test_settings(), exporter=InMemorySpanExporter())
    configure_logging("INFO")
    with get_tracer("t").start_as_current_span("x"):
        logging.getLogger("t").info("hi")
    line = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert line["msg"] == "hi" and len(line["trace_id"]) == 32 and len(line["span_id"]) == 16


def test_log_line_without_span_has_null_trace(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging("INFO")
    logging.getLogger("t").info("plain")
    line = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert line["trace_id"] is None
