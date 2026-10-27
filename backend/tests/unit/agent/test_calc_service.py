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
