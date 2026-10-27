"""Deterministic replay (spec 8.3): re-run a past agent run from its recorded LLM responses.

Responses are keyed by the exact request (provider/model pin or role + the full request), so a
replay that sends anything different from the original run fails loudly instead of drifting.
"""

from collections import defaultdict, deque
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import replace
from typing import TYPE_CHECKING, Any
from uuid import UUID

from filing_analyst.llm.cache import cache_key
from filing_analyst.llm.config import RouteConfig
from filing_analyst.llm.protocols import ChatClient
from filing_analyst.llm.types import ChatRequest, ChatResponse

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

    from filing_analyst.agent.deps import AgentDeps
    from filing_analyst.auth.principal import Principal

Sink = Callable[[str, ChatResponse], Awaitable[None]]


class ReplayMissError(RuntimeError):  # not ValueError: nothing may swallow it as "unparseable"
    def __init__(self, key: str) -> None:
        super().__init__(f"no recorded response for request {key[:12]}…: the run diverged")
        self.key = key


def fixture_key(req: ChatRequest, role: str, pin: RouteConfig | None) -> str:
    return cache_key(pin.provider, pin.model, req) if pin else cache_key("unpinned", role, req)


class RecordingChatClient:
    def __init__(self, inner: ChatClient, sink: Sink) -> None:
        self._inner, self._sink = inner, sink

    async def chat(self, req: ChatRequest, *, role: str, **kw: Any) -> ChatResponse:
        resp = await self._inner.chat(req, role=role, **kw)
        await self._sink(fixture_key(req, role, kw.get("pin")), resp)
        return resp


class ReplayChatClient:
    """Serves recorded responses in order per request key (a key may repeat within a run)."""

    def __init__(self, recorded: Iterable[tuple[str, ChatResponse]]) -> None:
        self._by_key: dict[str, deque[ChatResponse]] = defaultdict(deque)
        for key, resp in recorded:
            self._by_key[key].append(resp)

    async def chat(self, req: ChatRequest, *, role: str, **kw: Any) -> ChatResponse:
        key = fixture_key(req, role, kw.get("pin"))
        if not self._by_key.get(key):
            raise ReplayMissError(key)
        return self._by_key[key].popleft()


async def replay_run(
    deps: "AgentDeps",
    sm_app: "async_sessionmaker[AsyncSession]",
    principal: "Principal",
    run_id: UUID,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Re-execute a run's graph from its recorded LLM responses (tools run again over the same
    data). Returns (stored answer, replayed answer); a divergence raises ReplayMissError."""
    from langgraph.checkpoint.memory import InMemorySaver
    from sqlalchemy import text

    from filing_analyst.agent.graph import build_graph, run_config
    from filing_analyst.db.tenant import tenant_session

    async with tenant_session(
        sm_app, tenant_id=principal.tenant_id, user_id=principal.user_id
    ) as s:
        run = (
            await s.execute(
                text("select question, history, eval_mode, answer from agent_runs where id = :r"),
                {"r": run_id},
            )
        ).first()
        if run is None:
            raise LookupError("no such run")
        rows = await s.execute(
            text("select key, response from agent_llm_responses where run_id = :r order by n"),
            {"r": run_id},
        )
        recorded = [(r.key, ChatResponse.model_validate(r.response)) for r in rows]
    graph = build_graph(replace(deps, llm=ReplayChatClient(recorded)), InMemorySaver())
    out = await graph.ainvoke(
        {"question": run.question, "history": run.history, "eval_mode": run.eval_mode},
        run_config(f"{run_id}:replay", None, principal, run.eval_mode),
    )
    return run.answer, out.get("answer")
