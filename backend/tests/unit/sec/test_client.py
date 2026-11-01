from pathlib import Path

import httpx
import pytest
import respx

from filing_analyst.sec.client import EdgarClient, SecError, SecNotFoundError

UA = "Jane Doe jane@example.com"
URL = "https://data.sec.gov/submissions/CIK0000320193.json"


class FakeTime:
    def __init__(self) -> None:
        self.now = 0.0
        self.slept = 0.0

    def clock(self) -> float:
        return self.now

    async def sleep(self, s: float) -> None:
        self.now += s
        self.slept += s


def client(tmp_path: Path, t: FakeTime | None = None, rate: float = 5.0) -> EdgarClient:
    t = t or FakeTime()
    return EdgarClient(UA, rate, tmp_path, sleep=t.sleep, clock=t.clock)


@respx.mock
async def test_user_agent_sent_and_cache_hit_skips_http(tmp_path: Path) -> None:
    route = respx.get(URL).mock(return_value=httpx.Response(200, json={"name": "Apple"}))
    c = client(tmp_path)
    assert (await c.get_json(URL)) == {"name": "Apple"}
    assert (await c.get_json(URL)) == {"name": "Apple"}
    assert route.call_count == 1
    assert route.calls[0].request.headers["user-agent"] == UA


@respx.mock
async def test_ttl_expiry_refetches(tmp_path: Path) -> None:
    route = respx.get(URL).mock(return_value=httpx.Response(200, json={}))
    c = client(tmp_path)
    await c.get_json(URL, ttl_s=0)
    await c.get_json(URL, ttl_s=0)
    assert route.call_count == 2


@respx.mock
async def test_rate_limit_spaces_requests(tmp_path: Path) -> None:
    t = FakeTime()
    c = client(tmp_path, t, rate=5.0)
    for i in range(11):
        respx.get(f"https://www.sec.gov/f{i}").mock(return_value=httpx.Response(200, content=b"x"))
        await c.get_bytes(f"https://www.sec.gov/f{i}")
    assert t.slept == pytest.approx(2.0)


@respx.mock
async def test_retries_429_then_succeeds(tmp_path: Path) -> None:
    route = respx.get(URL).mock(
        side_effect=[httpx.Response(429), httpx.Response(503), httpx.Response(200, json={"ok": 1})]
    )
    assert (await client(tmp_path).get_json(URL)) == {"ok": 1} and route.call_count == 3


@respx.mock
async def test_gives_up_after_retries(tmp_path: Path) -> None:
    respx.get(URL).mock(return_value=httpx.Response(503))
    with pytest.raises(SecError):
        await client(tmp_path).get_json(URL)


@respx.mock
async def test_404_raises_not_found(tmp_path: Path) -> None:
    respx.get(URL).mock(return_value=httpx.Response(404))
    with pytest.raises(SecNotFoundError):
        await client(tmp_path).get_json(URL)


def test_requires_contact_user_agent(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        EdgarClient("no contact", 5.0, tmp_path)


def test_rate_ceiling(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        EdgarClient(UA, 11.0, tmp_path)
