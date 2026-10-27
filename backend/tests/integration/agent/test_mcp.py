import json
from typing import Any

import httpx2
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from filing_analyst.db.tenant import tenant_session
from tests.embedders import HashEmbedder
from tests.integration.agent.test_api import ask, clients  # noqa: F401 - fixture

SM = async_sessionmaker[AsyncSession]
NOTE = "Zephyrine channel checks point to Apple services upside."


async def key_for(client: Any) -> str:
    r = await client.post("/api/v1/api-keys", json={"name": "mcp"})
    return str(r.json()["key"])


async def call_tools(
    app: Any, key: str, calls: list[tuple[str, dict[str, Any]]]
) -> tuple[list[str], list[str]]:
    transport = httpx2.ASGITransport(app=app)
    headers = {"Authorization": f"Bearer {key}"}
    async with httpx2.AsyncClient(
        transport=transport, base_url="http://test", headers=headers
    ) as http:
        async with streamable_http_client("http://test/mcp/", http_client=http) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                names = [t.name for t in (await session.list_tools()).tools]
                outputs = []
                for name, args in calls:
                    res = await session.call_tool(name, args)
                    outputs.append(res.content[0].text)  # type: ignore[union-attr]
    return names, outputs


async def test_mcp_tools_are_scoped_by_team_api_key(
    clients: dict[str, Any], worker_sessionmaker: SM
) -> None:  # noqa: F811
    app = clients["ada"]._transport.app  # the same FastAPI app the HTTP clients use
    northwind_key, contoso_key = await key_for(clients["ada"]), await key_for(clients["grace"])
    async with clients["owner"].connect() as c:
        northwind = (
            await c.execute(text("select id from tenants where slug = 'northwind'"))
        ).scalar_one()
    async with tenant_session(worker_sessionmaker, tenant_id=northwind, user_id=None) as s:
        doc = (
            await s.execute(
                text(
                    "insert into documents (tenant_id, source_kind, title, text, content_hash, parser_version) values (:t, 'team_note', 'n', :x, '\\x02', '3') returning id"
                ),
                {"t": northwind, "x": NOTE},
            )
        ).scalar_one()
        vec = "[" + ",".join(f"{x:.6f}" for x in HashEmbedder().embed_documents([NOTE])[0]) + "]"
        await s.execute(
            text(
                "insert into chunks (document_id, tenant_id, strategy, ordinal, kind, text, embed_text, char_start, char_end, "
                "source_kind, company_cik, embedding) values (:d, :t, 'section_tables', 0, 'text', :x, :x, 0, 10, 'team_note', "
                "'0000320193', cast(:v as vector))"
            ),
            {"d": doc, "t": northwind, "x": NOTE, "v": vec},
        )
    search = ("search_documents", {"query": "Zephyrine services upside", "tickers": ["AAPL"]})
    fact = ("get_financial_fact", {"ticker": "AAPL", "metric": "revenue", "fiscal_year": 2024})
    async with app.state.mcp.session_manager.run():
        names, (a_search, a_fact) = await call_tools(app, northwind_key, [search, fact])
        _, (b_search,) = await call_tools(app, contoso_key, [search])
        _, (answer,) = await call_tools(
            app,
            northwind_key,
            [("ask_analyst", {"question": "What was Apple's revenue in fiscal 2024?"})],
        )
    assert set(names) == {"search_documents", "get_financial_fact", "ask_analyst"}
    assert "391035000000" in a_fact
    assert NOTE in a_search and NOTE not in b_search  # another team's note never leaks
    assert json.loads(answer)["claims"][0]["verified"]


async def test_mcp_without_a_key_is_401(clients: dict[str, Any]) -> None:  # noqa: F811
    app = clients["ada"]._transport.app
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://test") as http:
        for headers in ({}, {"Authorization": "Bearer not-a-key"}):
            r = await http.post(
                "/mcp/", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, headers=headers
            )
            assert r.status_code == 401
