import threading
from collections.abc import Iterator
from decimal import Decimal

import pytest

from filing_analyst.agent.calc_client import CalcClient
from filing_analyst.agent.calc_expr import CalcError


@pytest.fixture
def server() -> Iterator[str]:
    from calc.server import make_server

    srv = make_server("127.0.0.1", 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


async def test_eval_round_trip(server: str) -> None:
    client = CalcClient(server)
    assert await client.eval("a / b * 100", {"a": Decimal(1), "b": Decimal(4)}) == Decimal(25)
    with pytest.raises(CalcError) as e:
        await client.eval("__import__('os')", {})
    assert e.value.code == "forbidden"
    await client.aclose()


async def test_unreachable_sandbox_is_unavailable() -> None:
    client = CalcClient("http://127.0.0.1:9", timeout_s=0.5)
    with pytest.raises(CalcError) as e:
        await client.eval("1+1", {})
    assert e.value.code == "unavailable"
    await client.aclose()


def _raw(server: str, payload: bytes, wait_s: float = 2.0) -> bytes:
    import socket

    host, port = server.removeprefix("http://").split(":")
    with socket.create_connection((host, int(port)), timeout=wait_s + 3) as s:
        s.sendall(payload)
        s.settimeout(wait_s + 3)
        chunks = []
        while chunk := s.recv(4096):
            chunks.append(chunk)
        return b"".join(chunks)


def test_negative_content_length_is_refused(server: str) -> None:
    reply = _raw(server, b"POST /eval HTTP/1.1\r\nHost: x\r\nContent-Length: -1\r\n\r\n{}")
    assert reply.startswith(b"HTTP/1.0 400") or reply.startswith(b"HTTP/1.1 400")


def test_a_slow_sender_is_cut_off(server: str, monkeypatch: pytest.MonkeyPatch) -> None:
    import time

    from calc.server import Handler

    monkeypatch.setattr(Handler, "timeout", 0.5)
    started = time.monotonic()
    _raw(server, b"POST /eval HTTP/1.1\r\nHost: x\r\nContent-Length: 50\r\n\r\n{", wait_s=0.5)
    assert time.monotonic() - started < 3  # the server closed it; it didn't wait forever


def test_handler_ships_with_a_read_timeout() -> None:
    from calc.server import Handler

    assert Handler.timeout is not None and 0 < Handler.timeout <= 10
