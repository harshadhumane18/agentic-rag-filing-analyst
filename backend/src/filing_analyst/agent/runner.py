"""AgentRunner: runs the graph durably and streams its events (spec 8.3).

- Every run has an `agent_runs` record; every event is saved to `agent_events` (contiguous seq)
  *before* it is yielded, so a reconnecting client or a replay never misses one.
- The graph is checkpointed in Postgres after every node, on a connection acting as the run's
  owner (checkpoint RLS follows run ownership). A run killed mid-node resumes from its last
  checkpoint; the interrupted node re-runs (tools are reads; the only side effect, ingestion,
  happens in `approvals.decide`, outside the graph).
- The graph runs in its own task: a client that disconnects doesn't stop the run.
"""

import asyncio
import json
import time
from collections.abc import AsyncIterator
from dataclasses import replace
from decimal import Decimal
from typing import Any
from uuid import UUID

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.types import Command
from psycopg import AsyncConnection
from psycopg_pool import AsyncConnectionPool
from pydantic import TypeAdapter
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from filing_analyst.agent.deps import AgentDeps
from filing_analyst.agent.events import AgentEvent
from filing_analyst.agent.graph import build_graph, run_config
from filing_analyst.agent.replay import RecordingChatClient
from filing_analyst.auth.principal import Principal
from filing_analyst.db.tenant import tenant_session
from filing_analyst.llm.types import ChatResponse
from filing_analyst.memory.context import ConversationContext
from filing_analyst.metrics import AGENT_RUNS, AGENT_SECONDS
from filing_analyst.telemetry import get_tracer

_EVENT: TypeAdapter[Any] = TypeAdapter(AgentEvent)
RESUMABLE = ("running", "interrupted", "awaiting_approval")


async def _try_lock(conn: Any, run_id: UUID) -> bool:
    cur = await conn.execute(
        "select pg_try_advisory_lock(hashtextextended(%s, 0)) as ok", (str(run_id),)
    )
    row = await cur.fetchone()
    return bool(row["ok"] if isinstance(row, dict) else row[0])


class RunBusy(Exception):
    """The run is already being driven (by this process or another): one driver per run."""

    def __init__(self, run_id: UUID) -> None:
        super().__init__(f"run {run_id} is already in progress")
        self.run_id = run_id


async def reset_connection(conn: AsyncConnection[Any]) -> None:
    """Pool reset hook: drop the session-level identity before the next borrower."""
    await conn.execute("RESET ALL")


class AgentRunner:
    def __init__(
        self,
        deps: AgentDeps,
        sm_app: async_sessionmaker[AsyncSession],
        pool: AsyncConnectionPool[Any],
    ) -> None:
        self._deps, self._sm, self._pool = deps, sm_app, pool
        # runs this process is driving or about to drive -> when reserved (monotonic)
        self._live: dict[UUID, float] = {}
        self.reservation_ttl_s = 60.0  # a reservation with no task behind it expires
        self._tasks: dict[UUID, asyncio.Task[None]] = {}

    def _session(self, p: Principal) -> Any:
        return tenant_session(self._sm, tenant_id=p.tenant_id, user_id=p.user_id)

    # ---- queries ---------------------------------------------------------------------------

    def reserve(self, run_id: UUID) -> None:
        """Claim a run for this process; RunBusy if something here is already driving it. A
        reservation whose stream never started (a client gone before the response began) has no
        task behind it and is taken over once it is older than reservation_ttl_s."""
        since = self._live.get(run_id)
        if since is not None:
            stale = run_id not in self._tasks and time.monotonic() - since >= self.reservation_ttl_s
            if not stale:
                raise RunBusy(run_id)
        self._live[run_id] = time.monotonic()

    def release(self, run_id: UUID) -> None:
        self._live.pop(run_id, None)

    async def locked_elsewhere(self, run_id: UUID) -> bool:
        """Another API process holds the run's advisory lock (it's driving the run right now)."""
        async with self._pool.connection() as conn:
            got = await _try_lock(conn, run_id)
            if got:
                await conn.execute(
                    "select pg_advisory_unlock(hashtextextended(%s, 0))", (str(run_id),)
                )
        return not got

    async def status(self, p: Principal, run_id: UUID) -> str | None:
        async with self._session(p) as s:
            status = await s.scalar(
                text("select status from agent_runs where id = :r"), {"r": run_id}
            )
            return str(status) if status is not None else None

    async def events(self, p: Principal, run_id: UUID, after: int = 0) -> list[Any]:
        async with self._session(p) as s:
            rows = await s.execute(
                text(
                    "select payload from agent_events where run_id = :r and seq > :a "
                    "and type <> 'llm_response' order by seq"
                ),
                {"r": run_id, "a": after},
            )
            return [_EVENT.validate_python(r.payload) for r in rows]

    async def sweep(self, older_than_s: float = 300.0) -> int:
        async with tenant_session(self._sm, tenant_id=None, user_id=None) as s:
            return int(
                await s.scalar(
                    text("select agent.sweep_interrupted(make_interval(secs => :s))"),
                    {"s": older_than_s},
                )
                or 0
            )

    def kill(self, run_id: UUID) -> None:
        """Cancel a run's task, as if its process died (tests and the kill-and-resume demo)."""
        task = self._tasks.get(run_id)
        if task is not None:
            task.cancel()

    # ---- runs ------------------------------------------------------------------------------

    async def start(
        self,
        p: Principal,
        question: str,
        conversation_id: UUID | None = None,
        eval_mode: bool = False,
    ) -> AsyncIterator[Any]:
        async with self._session(p) as s:
            history = []
            if conversation_id is not None:
                ctx = ConversationContext(self._deps.llm, self._deps.context_budget_tokens)
                history = await ctx.history(s, p, conversation_id)
            run_id = UUID(
                str(
                    await s.scalar(
                        text(
                            "insert into agent_runs (tenant_id, user_id, conversation_id, "
                            "question, status, eval_mode, history) "
                            "values (:t, :u, :c, :q, 'running', :e, cast(:h as jsonb)) returning id"
                        ),
                        {
                            "t": p.tenant_id,
                            "u": p.user_id,
                            "c": conversation_id,
                            "q": question,
                            "e": eval_mode,
                            "h": json.dumps(history),
                        },
                    )
                )
            )
            if conversation_id is not None:
                await s.execute(
                    text(
                        "insert into messages (conversation_id, tenant_id, user_id, role, content, "
                        "run_id) values (:c, :t, :u, 'user', :q, :r)"
                    ),
                    {
                        "c": conversation_id,
                        "t": p.tenant_id,
                        "u": p.user_id,
                        "q": question,
                        "r": run_id,
                    },
                )
        self.reserve(run_id)  # a fresh id: nothing else can be driving it
        graph_input = {"question": question, "history": history, "eval_mode": eval_mode}
        first = ("run_started", {"question": question})
        try:
            async for ev in self._drive(p, run_id, graph_input, eval_mode, first):
                yield ev
        except BaseException:
            self._release_unstarted(run_id)
            raise

    async def resume(
        self, p: Principal, run_id: UUID, resume_value: Any | None = None
    ) -> AsyncIterator[Any]:
        try:
            async for ev in self._resume(p, run_id, resume_value):
                yield ev
        except BaseException:
            self._release_unstarted(run_id)
            raise

    def _release_unstarted(self, run_id: UUID) -> None:
        """Failed before its task existed: nothing is driving the run, so free it. Once the task
        runs, its own `finally` releases it (a client disconnect must not)."""
        if run_id not in self._tasks:
            self.release(run_id)

    async def _resume(
        self, p: Principal, run_id: UUID, resume_value: Any | None = None
    ) -> AsyncIterator[Any]:
        async with self._session(p) as s:
            row = (
                await s.execute(
                    text("select status, eval_mode from agent_runs where id = :r for update"),
                    {"r": run_id},
                )
            ).first()
            if row is None or row.status not in RESUMABLE:
                self.release(run_id)  # reserved by the caller; nothing will drive it now
                raise LookupError("no resumable run with that id")
            await s.execute(
                text("update agent_runs set status = 'running' where id = :r"), {"r": run_id}
            )
        command: Command[Any] | None = (
            Command(resume=resume_value) if resume_value is not None else None
        )
        async for ev in self._drive(p, run_id, command, row.eval_mode, None):
            yield ev

    async def _drive(
        self,
        p: Principal,
        run_id: UUID,
        graph_input: Any,
        eval_mode: bool,
        first: tuple[str, dict[str, Any]] | None,
    ) -> AsyncIterator[Any]:
        queue: asyncio.Queue[Any] = asyncio.Queue()
        async with self._session(p) as s:
            seq = int(
                await s.scalar(
                    text("select coalesce(max(seq), 0) from agent_events where run_id = :r"),
                    {"r": run_id},
                )
                or 0
            )
        started = time.monotonic()

        async def emit(kind: str, **payload: Any) -> None:
            nonlocal seq
            seq += 1
            ev = _EVENT.validate_python({"type": kind, "run_id": run_id, "seq": seq, **payload})
            async with self._session(p) as s:
                await s.execute(
                    text(
                        "insert into agent_events (run_id, seq, tenant_id, user_id, type, payload) "
                        "values (:r, :q, :t, :u, :k, cast(:p as jsonb))"
                    ),
                    {
                        "r": run_id,
                        "q": seq,
                        "t": p.tenant_id,
                        "u": p.user_id,
                        "k": kind,
                        "p": ev.model_dump_json(),
                    },
                )
            await queue.put(ev)

        async with self._session(p) as s:
            n = int(
                await s.scalar(
                    text("select count(*) from agent_llm_responses where run_id = :r"),
                    {"r": run_id},
                )
                or 0
            )

        async def record(key: str, resp: ChatResponse) -> None:
            nonlocal n
            n += 1
            async with self._session(p) as s:
                await s.execute(
                    text(
                        "insert into agent_llm_responses (run_id, n, tenant_id, user_id, key, "
                        "response) values (:r, :n, :t, :u, :k, cast(:v as jsonb))"
                    ),
                    {
                        "r": run_id,
                        "n": n,
                        "t": p.tenant_id,
                        "u": p.user_id,
                        "k": key,
                        "v": resp.model_dump_json(),
                    },
                )

        deps = replace(self._deps, llm=RecordingChatClient(self._deps.llm, record))

        async def execute() -> None:
            try:
                if first is not None:
                    await emit(first[0], **first[1])
                async with self._pool.connection() as conn:
                    await conn.execute(
                        "select set_config('app.tenant_id', %s, false), "
                        "set_config('app.user_id', %s, false)",
                        (str(p.tenant_id), str(p.user_id)),
                    )
                    # one driver per run across API processes: held on the run's own connection
                    # for the whole run (and released by Postgres if the process dies)
                    if not await _try_lock(conn, run_id):
                        await emit("error", message="run_busy: this run is already in progress")
                        await emit("run_finished", status="busy")
                        return
                    graph = build_graph(deps, AsyncPostgresSaver(conn))
                    # durability="sync": a step's checkpoint is committed before the next step
                    # starts (the default writes it in the background, so a crash could lose it)
                    with get_tracer("filing_analyst.agent").start_as_current_span(
                        "agent.run", attributes={"fa.run_id": str(run_id), "fa.eval": eval_mode}
                    ):
                        try:
                            out = await graph.ainvoke(
                                graph_input,
                                run_config(str(run_id), emit, p, eval_mode),
                                durability="sync",
                            )
                        finally:
                            await conn.execute(
                                "select pg_advisory_unlock(hashtextextended(%s, 0))",
                                (str(run_id),),
                            )
                status, usage = await self._finish(p, run_id, out, time.monotonic() - started)
                AGENT_RUNS.labels(status).inc()
                AGENT_SECONDS.observe(time.monotonic() - started)
                await emit(
                    "run_finished",
                    status=status,
                    steps=int(usage.get("steps", 0)),
                    tokens=int(usage.get("tokens", 0)),
                )
            except asyncio.CancelledError:
                raise  # killed: the run stays 'running' and resumes from its last checkpoint
            except Exception as exc:  # a failed run is recorded, never silently lost
                async with self._session(p) as s:
                    await s.execute(
                        text(
                            "update agent_runs set status = 'failed', error = :e, "
                            "finished_at = now() where id = :r"
                        ),
                        {"e": f"{type(exc).__name__}: {exc}"[:500], "r": run_id},
                    )
                await emit("error", message=f"{type(exc).__name__}: {exc}"[:500])
                await emit("run_finished", status="failed")
            finally:
                self._tasks.pop(run_id, None)
                self.release(run_id)
                queue.put_nowait(None)

        task = asyncio.create_task(execute())
        self._tasks[run_id] = task
        while (ev := await queue.get()) is not None:
            yield ev

    async def _finish(
        self, p: Principal, run_id: UUID, out: dict[str, Any], elapsed_s: float
    ) -> tuple[str, dict[str, Any]]:
        answer = out.get("answer")
        usage = out.get("usage") or {}
        if "__interrupt__" in out:
            status = "awaiting_approval"
        elif answer and answer.get("abstained"):
            status = "abstained"
        else:
            status = "done"
        async with self._session(p) as s:
            cost = await s.scalar(
                text("select sum(cost_usd) from llm_calls where request_id = :r"),
                {"r": str(run_id)},
            )
            conversation = await s.scalar(
                text(
                    "update agent_runs set status = :st, steps_used = :steps, tokens_in = :ti, "
                    "tokens_out = :to, cost_usd = :c, latency_ms = :l, answer = cast(:a as jsonb), "
                    "finished_at = case when :st = 'awaiting_approval' then null else now() end "
                    "where id = :r returning conversation_id"
                ),
                {
                    "st": status,
                    "steps": int(usage.get("steps", 0)),
                    "ti": int(usage.get("tokens_in", 0)),
                    "to": int(usage.get("tokens_out", 0)),
                    "c": Decimal(cost) if cost is not None else None,
                    "l": int(elapsed_s * 1000),
                    "a": None if answer is None else json.dumps(answer),
                    "r": run_id,
                },
            )
            if conversation is not None and answer is not None:
                await s.execute(
                    text(
                        "insert into messages (conversation_id, tenant_id, user_id, role, content, "
                        "run_id) values (:c, :t, :u, 'assistant', :m, :r)"
                    ),
                    {
                        "c": conversation,
                        "t": p.tenant_id,
                        "u": p.user_id,
                        "m": answer["answer_markdown"],
                        "r": run_id,
                    },
                )
        return status, usage
