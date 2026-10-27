"""Short-term memory: the stored summary is created once, reused, and extended (spec 10)."""

from typing import Any
from uuid import UUID

from sqlalchemy import text

from filing_analyst.auth.principal import Principal, Role
from filing_analyst.db.tenant import tenant_session
from filing_analyst.memory.context import ConversationContext
from tests.integration.agent.test_api import clients, reply  # noqa: F401  # fixture


class CountingLlm:
    def __init__(self) -> None:
        self.calls: list[str] = []

    async def chat(self, req: Any, **kw: Any) -> Any:
        assert kw["data_class"].value == "private"  # conversation text is user-originated
        self.calls.append(req.messages[-1].content)
        return reply(f"summary #{len(self.calls)}")


async def _setup(owner: Any, sm: Any, n: int) -> tuple[Principal, UUID]:
    async with owner.connect() as c:
        tenant, user = (
            await c.execute(
                text(
                    "select m.tenant_id, m.user_id from memberships m "
                    "join users u on u.id = m.user_id where u.email = 'ada@northwind.test'"
                )
            )
        ).one()
    p = Principal(user, tenant, Role.ADMIN, "session")
    async with tenant_session(sm, tenant_id=tenant, user_id=user) as s:
        conv = await s.scalar(
            text(
                "insert into conversations (tenant_id, user_id, title) values (:t, :u, 'c') returning id"
            ),
            {"t": tenant, "u": user},
        )
        await add_turns(s, p, conv, 0, n)
    return p, conv


async def add_turns(s: Any, p: Principal, conv: UUID, start: int, n: int) -> None:
    for i in range(start, start + n):
        await s.execute(
            text(
                "insert into messages (conversation_id, tenant_id, user_id, role, content, created_at) "
                "values (:c, :t, :u, :r, :x, now() + make_interval(secs => :i))"
            ),
            {
                "c": conv,
                "t": p.tenant_id,
                "u": p.user_id,
                "r": "user" if i % 2 == 0 else "assistant",
                "x": f"turn {i} " + "y" * 400,
                "i": i,
            },
        )


async def test_summary_is_created_reused_and_extended(
    clients: dict[str, Any], app_sessionmaker: Any
) -> None:
    p, conv = await _setup(clients["owner"], app_sessionmaker, 6)
    llm = CountingLlm()
    ctx = ConversationContext(llm, budget_tokens=250)  # about two 400-char turns
    async with tenant_session(app_sessionmaker, tenant_id=p.tenant_id, user_id=p.user_id) as s:
        h = await ctx.history(s, p, conv)
    assert h[0] == {"role": "summary", "content": "summary #1"}
    assert [t["content"][:6] for t in h[1:]] == ["turn 4", "turn 5"]
    assert "turn 0" in llm.calls[0] and "turn 3" in llm.calls[0] and "turn 4" not in llm.calls[0]

    async with tenant_session(app_sessionmaker, tenant_id=p.tenant_id, user_id=p.user_id) as s:
        assert (await ctx.history(s, p, conv))[0]["content"] == "summary #1"
    assert len(llm.calls) == 1  # nothing new aged out: the stored summary is reused

    async with tenant_session(app_sessionmaker, tenant_id=p.tenant_id, user_id=p.user_id) as s:
        await add_turns(s, p, conv, 6, 2)
        h = await ctx.history(s, p, conv)
    assert len(llm.calls) == 2 and h[0]["content"] == "summary #2"
    extend = llm.calls[1]  # only the newly aged turns, on top of the previous summary
    assert (
        "summary #1" in extend
        and "turn 4" in extend
        and "turn 5" in extend
        and "turn 3" not in extend
    )
    assert [t["content"][:6] for t in h[1:]] == ["turn 6", "turn 7"]


async def test_summaries_are_private_to_the_user(
    clients: dict[str, Any], app_sessionmaker: Any
) -> None:
    p, conv = await _setup(clients["owner"], app_sessionmaker, 6)
    async with tenant_session(app_sessionmaker, tenant_id=p.tenant_id, user_id=p.user_id) as s:
        await ConversationContext(CountingLlm(), 250).history(s, p, conv)
    async with clients["owner"].connect() as c:
        grace_t, grace_u = (
            await c.execute(
                text(
                    "select m.tenant_id, m.user_id from memberships m "
                    "join users u on u.id = m.user_id where u.email = 'grace@contoso.test'"
                )
            )
        ).one()
        assert await c.scalar(text("select count(*) from conversation_summaries")) == 1
    async with tenant_session(app_sessionmaker, tenant_id=grace_t, user_id=grace_u) as s:
        assert await s.scalar(text("select count(*) from conversation_summaries")) == 0


async def test_failed_summary_falls_back_to_recent_turns(
    clients: dict[str, Any], app_sessionmaker: Any
) -> None:
    class Down:
        async def chat(self, req: Any, **kw: Any) -> Any:
            raise RuntimeError("all providers down")

    p, conv = await _setup(clients["owner"], app_sessionmaker, 6)
    async with tenant_session(app_sessionmaker, tenant_id=p.tenant_id, user_id=p.user_id) as s:
        h = await ConversationContext(Down(), 250).history(s, p, conv)
    assert [t["content"][:6] for t in h] == ["turn 4", "turn 5"]
