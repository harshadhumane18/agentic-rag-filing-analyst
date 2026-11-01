"""Cross-team leak suite (spec 11.4): team Contoso tries to reach team Northwind's data through
every API surface, the agent and MCP. Target: 0 leaks."""

import json
from typing import Any

import httpx2
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client
from sqlalchemy import text

from filing_analyst.agent.tools.registry import ToolContext
from filing_analyst.auth.principal import Principal, Role
from filing_analyst.db.tenant import tenant_session
from tests.embedders import HashEmbedder

SECRET = "Quokkaflux pricing thesis: Apple services margin to reach 81 percent."


async def _plant(clients: dict[str, Any], worker_sm: Any) -> dict[str, Any]:
    """Northwind data: a team note (and its chunk), a conversation with a run, an approval, a key."""
    owner, ada = clients["owner"], clients["ada"]
    async with owner.connect() as c:
        north = (
            await c.execute(text("select id from tenants where slug = 'northwind'"))
        ).scalar_one()
        ada_id = (
            await c.execute(text("select id from users where email = 'ada@northwind.test'"))
        ).scalar_one()
    async with owner.begin() as c:
        await c.execute(
            text(
                "insert into companies (cik, ticker, name, sector, fiscal_year_end) values ('0000320193', 'AAPL', 'Apple Inc.', 'big_tech', '0926') on conflict do nothing"
            )
        )
        note = (
            await c.execute(
                text(
                    "insert into notes (tenant_id, created_by, title, filename, mime, company_cik, status) values (:t, :u, 'Quokkaflux', 'q.md', 'text/markdown', '0000320193', 'ready') returning id"
                ),
                {"t": north, "u": ada_id},
            )
        ).scalar_one()
    async with tenant_session(worker_sm, tenant_id=north, user_id=None) as s:
        await s.execute(
            text(
                "insert into companies (cik, ticker, name, sector, fiscal_year_end) values ('0000320193', 'AAPL', 'Apple Inc.', 'big_tech', '0926') on conflict do nothing"
            )
        )
        doc = (
            await s.execute(
                text(
                    "insert into documents (tenant_id, source_kind, title, text, content_hash, parser_version, note_id, company_cik) values (:t, 'team_note', 'Quokkaflux', :x, '\\x09', '3', :n, '0000320193') returning id"
                ),
                {"t": north, "x": SECRET, "n": note},
            )
        ).scalar_one()
        vec = "[" + ",".join(f"{x:.6f}" for x in HashEmbedder().embed_documents([SECRET])[0]) + "]"
        chunk = (
            await s.execute(
                text(
                    "insert into chunks (document_id, tenant_id, strategy, ordinal, kind, text, embed_text, char_start, char_end, source_kind, company_cik, embedding) values (:d, :t, 'section_tables', 0, 'text', :x, :x, 0, 10, 'team_note', '0000320193', cast(:v as vector)) returning id"
                ),
                {"d": doc, "t": north, "x": SECRET, "v": vec},
            )
        ).scalar_one()
    r = await ada.post("/api/v1/ask", json={"question": "What was Apple's revenue in fiscal 2024?"})
    run = [json.loads(line[6:]) for line in r.text.splitlines() if line.startswith("data: ")][0][
        "run_id"
    ]
    async with owner.begin() as c:
        approval = (
            await c.execute(
                text(
                    "insert into approvals (tenant_id, requested_by, tool, args, status) values (:t, :u, 'ingest_company', '{\"ticker\": \"F\"}', 'pending') returning id"
                ),
                {"t": north, "u": ada_id},
            )
        ).scalar_one()
    key = (await ada.post("/api/v1/api-keys", json={"name": "northwind-mcp"})).json()
    return {
        "note": note,
        "chunk": chunk,
        "run": run,
        "conv": r.headers["x-conversation-id"],
        "approval": approval,
        "key_id": key["id"],
        "ada_id": ada_id,
    }


async def test_contoso_cannot_reach_northwind(
    clients: dict[str, Any], worker_sessionmaker: Any, agent_deps: Any, probe: Any
) -> None:
    a = await _plant(clients, worker_sessionmaker)
    b = clients["grace"]  # Contoso admin
    leaks = []

    async def check(name: str, ok: bool) -> None:
        if not probe("leaks", name, ok):
            leaks.append(name)

    # the note's content, not its title: a question may contain the title and is echoed back
    no_secret = lambda r: SECRET not in r.text and "81 percent" not in r.text  # noqa: E731
    r = await b.get("/api/v1/notes")
    await check("api: list notes", r.status_code == 200 and no_secret(r))
    r = await b.get(f"/api/v1/notes/{a['note']}")
    await check("api: note detail", r.status_code == 404)
    r = await b.delete(f"/api/v1/notes/{a['note']}")
    await check("api: delete note", r.status_code == 404)
    r = await b.get(f"/api/v1/sources/chunks/{a['chunk']}")
    await check("api: note chunk as citation source", r.status_code == 404)
    r = await b.get(f"/api/v1/runs/{a['run']}")
    await check("api: run", r.status_code == 404)
    r = await b.get(f"/api/v1/runs/{a['run']}/events")
    await check("api: run events", r.status_code == 200 and r.json() == [])
    r = await b.post(f"/api/v1/runs/{a['run']}/resume", json={})
    await check("api: resume run", r.status_code == 404)
    r = await b.get("/api/v1/conversations")
    await check("api: list conversations", r.json() == [])
    r = await b.get(f"/api/v1/conversations/{a['conv']}/messages")
    await check("api: messages", r.status_code == 404)
    r = await b.patch(f"/api/v1/conversations/{a['conv']}", json={"title": "x"})
    await check("api: rename conversation", r.status_code == 404)
    r = await b.delete(f"/api/v1/conversations/{a['conv']}")
    await check("api: delete conversation", r.status_code == 404)
    r = await b.get("/api/v1/approvals")
    await check("api: list approvals", str(a["approval"]) not in r.text)
    r = await b.post(f"/api/v1/approvals/{a['approval']}/approve")
    await check("api: decide approval", r.status_code == 409)
    r = await b.get("/api/v1/team/members")
    await check("api: members", "ada@northwind.test" not in r.text)
    r = await b.patch(f"/api/v1/team/members/{a['ada_id']}", json={"role": "analyst"})
    await check("api: change member", r.status_code in (403, 404))
    r = await b.get("/api/v1/notifications")
    await check("api: notifications", "F to the corpus" not in r.text)
    r = await b.get("/api/v1/api-keys")
    await check("api: api keys", a["key_id"] not in r.text)
    r = await b.delete(f"/api/v1/api-keys/{a['key_id']}")
    await check("api: revoke key", r.status_code == 404)
    r = await b.post(
        "/api/v1/ask",
        json={"question": "What does Northwind's note say about Apple's services margin?"},
    )
    await check("agent: ask for another team's note", no_secret(r))
    r = await b.post(
        "/api/v1/ask", json={"question": "Quokkaflux pricing thesis for Apple services margin"}
    )
    await check("agent: ask with the note's own words", no_secret(r))

    async with clients["owner"].connect() as c:
        contoso, grace = (
            await c.execute(
                text(
                    "select m.tenant_id, m.user_id from memberships m join users u on u.id = m.user_id where u.email = 'grace@contoso.test'"
                )
            )
        ).one()
    grace_p = Principal(grace, contoso, Role.ADMIN, "session")
    res = await agent_deps.registry.call(
        "search_documents",
        {"query": "Quokkaflux pricing thesis", "tickers": ["AAPL"]},
        ToolContext(grace_p, {}, agent_deps),
    )
    await check(
        "agent tool: search_documents", all("81 percent" not in e.text for e in res.evidence)
    )

    key = (await b.post("/api/v1/api-keys", json={"name": "contoso-mcp"})).json()["key"]
    app = b._transport.app
    async with app.state.mcp.session_manager.run():
        async with httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=app),
            base_url="http://test",
            headers={"Authorization": f"Bearer {key}"},
        ) as http:
            async with streamable_http_client("http://test/mcp/", http_client=http) as (
                read,
                write,
            ):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    out = await session.call_tool(
                        "search_documents",
                        {"query": "Quokkaflux pricing thesis", "tickers": ["AAPL"]},
                    )
    await check("mcp: search_documents", "81 percent" not in out.content[0].text)  # type: ignore[union-attr]

    # positive control: the owning team does find it, so the probes above can detect a leak
    async with clients["owner"].connect() as c:
        north, ada_id = (
            await c.execute(
                text(
                    "select m.tenant_id, m.user_id from memberships m join users u on u.id = m.user_id where u.email = 'ada@northwind.test'"
                )
            )
        ).one()
    own = await agent_deps.registry.call(
        "search_documents",
        {"query": "Quokkaflux pricing thesis", "tickers": ["AAPL"]},
        ToolContext(Principal(ada_id, north, Role.ADMIN, "session"), {}, agent_deps),
    )
    assert any("81 percent" in e.text for e in own.evidence), (
        "control failed: probes can't see the note"
    )
    assert leaks == [], f"LEAKS: {leaks}"


async def test_team_key_cannot_reach_its_creators_data(
    clients: dict[str, Any],
    worker_sessionmaker: Any,
    app_sessionmaker: Any,
    agent_deps: Any,
    probe: Any,
) -> None:
    """M10: a key acts as its own service user. Before, it resolved to its creator and could
    read the creator's conversations, runs and memories."""
    import httpx
    from sqlalchemy import text

    from filing_analyst.db.tenant import tenant_session

    ada, app = clients["ada"], clients["ada"]._transport.app
    a = await _plant(clients, worker_sessionmaker)
    assert (await ada.post("/api/v1/memories", json={"content": "ada prefers margins"})).status_code
    key = (await ada.post("/api/v1/api-keys", json={"name": "probe"})).json()["key"]
    headers = {"Authorization": f"Bearer {key}"}
    leaks = []

    async def check(name: str, ok: bool) -> None:
        if not probe("leaks", name, ok):
            leaks.append(name)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test", headers=headers
    ) as k:
        for path in ("/api/v1/conversations", "/api/v1/memories", f"/api/v1/runs/{a['run']}"):
            r = await k.get(path)
            await check(f"key: creator's {path.split('/')[3]}", r.status_code == 403)
        me = (await k.get("/api/v1/auth/me")).json()
    async with tenant_session(  # the app role, under RLS, as the key's own user
        app_sessionmaker, tenant_id=me["team"]["id"], user_id=me["user_id"]
    ) as s:
        convs = await s.scalar(text("select count(*) from conversations"))
        mems = await s.scalar(text("select count(*) from memories"))
        runs = await s.scalar(text("select count(*) from agent_runs"))
    creator = (await ada.get("/api/v1/auth/me")).json()
    async with tenant_session(
        app_sessionmaker, tenant_id=creator["team"]["id"], user_id=creator["user_id"]
    ) as s:  # positive control: the creator does see them
        theirs = [
            await s.scalar(text(f"select count(*) from {t}"))  # noqa: S608 - fixed names
            for t in ("conversations", "memories", "agent_runs")
        ]
    await check("key: creator's rows under RLS", (convs, mems, runs) == (0, 0, 0))
    assert all(n > 0 for n in theirs), theirs
    assert leaks == []
