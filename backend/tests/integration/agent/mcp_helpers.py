"""Calling the MCP server in-process with a team API key (shared by the MCP tests)."""

from typing import Any

import httpx2
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client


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
