"""Calculator sandbox: POST /eval {expr, variables} -> {result} | {error: {code, message}}.

Standard library only (no third-party code to attack). Runs as a non-root user in a read-only,
network-isolated container with CPU, memory and process limits (docker-compose.yml `calc`).
"""

import json
from decimal import Decimal, InvalidOperation
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from filing_analyst.agent.calc_expr import CalcError, evaluate

MAX_BODY = 16_384


class Handler(BaseHTTPRequestHandler):
    timeout = 5  # seconds per socket read: a slow or stalled sender can't hold a thread forever

    def _send(self, status: int, body: dict[str, Any]) -> None:
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        self._send(200, {"ok": True}) if self.path == "/health" else self._send(404, {})

    def do_POST(self) -> None:
        if self.path != "/eval":
            return self._send(404, {})
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        if length < 0:  # rfile.read(-1) would read until the client hangs up
            return self._send(400, {"error": {"code": "bad_request", "message": "bad length"}})
        if length > MAX_BODY:
            return self._send(413, {"error": {"code": "limit", "message": "request too large"}})
        try:
            req = json.loads(self.rfile.read(length))
            variables = {str(k): Decimal(str(v)) for k, v in (req.get("variables") or {}).items()}
            result = evaluate(str(req["expr"]), variables)
        except CalcError as exc:
            return self._send(200, {"error": {"code": exc.code, "message": exc.message}})
        except (ValueError, KeyError, TypeError, InvalidOperation):
            return self._send(400, {"error": {"code": "bad_request", "message": "invalid body"}})
        return self._send(200, {"result": str(result)})

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002 - stdlib signature
        return  # no request logging (expressions may contain user figures)


def make_server(host: str = "0.0.0.0", port: int = 8080) -> ThreadingHTTPServer:  # noqa: S104
    return ThreadingHTTPServer((host, port), Handler)


if __name__ == "__main__":
    make_server().serve_forever()
