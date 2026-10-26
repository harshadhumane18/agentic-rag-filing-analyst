from collections.abc import AsyncIterator

import httpx
import pytest
from pydantic import BaseModel

from filing_analyst.api.app import create_app
from filing_analyst.api.errors import ApiError
from tests.helpers import client_for, test_settings


class Typed(BaseModel):
    name: str


@pytest.fixture
async def client() -> AsyncIterator[httpx.AsyncClient]:
    app = create_app(test_settings())

    @app.get("/boom")
    async def boom() -> None:
        raise ApiError(418, "teapot", "short and stout")

    @app.get("/crash")
    async def crash() -> None:
        raise RuntimeError("secret detail")

    @app.post("/typed")
    async def typed(body: Typed) -> Typed:
        return body

    async with client_for(app) as c:
        yield c


async def test_live(client: httpx.AsyncClient) -> None:
    r = await client.get("/health/live")
    assert r.status_code == 200 and r.json() == {"status": "ok"}


async def test_request_id_echoed_and_generated(client: httpx.AsyncClient) -> None:
    r = await client.get("/health/live", headers={"X-Request-ID": "abc"})
    assert r.headers["X-Request-ID"] == "abc"
    generated = (await client.get("/health/live")).headers["X-Request-ID"]
    assert len(generated) >= 16 and generated != "abc"


async def test_invalid_request_id_replaced(client: httpx.AsyncClient) -> None:
    r = await client.get("/health/live", headers={"X-Request-ID": "bad id\nwith newline"})
    assert r.headers["X-Request-ID"] != "bad id\nwith newline"


async def test_api_error_shape(client: httpx.AsyncClient) -> None:
    r = await client.get("/boom")
    assert r.status_code == 418
    assert r.json() == {"error": {"code": "teapot", "message": "short and stout"}}


async def test_unhandled_exception_is_500_without_leaking(client: httpx.AsyncClient) -> None:
    r = await client.get("/crash")
    assert r.status_code == 500 and "secret detail" not in r.text
    assert r.json()["error"]["code"] == "internal_error"


async def test_validation_error_shape(client: httpx.AsyncClient) -> None:
    r = await client.post("/typed", json={})
    assert r.status_code == 422 and r.json()["error"]["code"] == "validation_error"


async def test_unknown_route_uses_error_shape(client: httpx.AsyncClient) -> None:
    r = await client.get("/nope")
    assert r.status_code == 404 and r.json()["error"]["code"] == "not_found"
