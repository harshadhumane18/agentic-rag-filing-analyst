"""AgentRunner: runs the graph durably and streams its events (spec 8.3).

- Every run has an `agent_runs` record; every event is saved to `agent_events` (contiguous seq)
  *before* it is yielded, so a reconnecting client or a replay never misses one.
- The graph is checkpointed in Postgres after every node, on a connection acting as the run's
  owner (checkpoint RLS follows run ownership). A run killed mid-node resumes from its last
  checkpoint; the interrupted node re-runs (tools are reads; the only side effect, ingestion,
  happens in `approvals.decide`, outside the graph).
- The graph runs in its own task: a client that disconnects doesn't stop the run.
- Runs are leased work (M11): the driving process holds `owner_id`/`lease_until` and renews it
  with a heartbeat. If it dies, the lease expires and another process's executor claims the run
  (`claim_next`) and continues from the checkpoint. A request resuming a run that is already
  being driven attaches to its event log (`tail`) instead of driving it twice. A graceful
  shutdown (`drain`) hands its runs back as 'queued'.
"""

import asyncio
import json
import logging
import os
import secrets
import socket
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
from filing_analyst.agent.nodes import TimeBudgetExhausted
from filing_analyst.agent.prompts import prompt_version
from filing_analyst.agent.replay import RecordingChatClient
from filing_analyst.auth.principal import Principal, Role
from filing_analyst.db.tenant import tenant_session
from filing_analyst.llm.errors import (
    AllProvidersFailedError,
    NoAllowedProviderError,
    PinnedRouteUnavailableError,
)
from filing_analyst.llm.types import ChatResponse
from filing_analyst.memory.context import ConversationContext
from filing_analyst.metrics import AGENT_RUNS, AGENT_SECONDS, RUNS_IN_FLIGHT
from filing_analyst.telemetry import get_tracer

_EVENT: TypeAdapter[Any] = TypeAdapter(AgentEvent)
RESUMABLE = ("queued", "running", "interrupted", "awaiting_approval")
# what a client is told when a run fails (the exception itself goes to the log and the row)
ERROR_MESSAGES = {
    "provider_unavailable": "The language models are unavailable right now. Try again shortly.",
    "time_budget_exhausted": "The question took longer than its time budget.",
    "internal_error": "Something went wrong on our side. The run was recorded for review.",
}


def error_code(exc: BaseException) -> str:
    if isinstance(
        exc, AllProvidersFailedError | NoAllowedProviderError | PinnedRouteUnavailableError
    ):
        return "provider_unavailable"
    if isinstance(exc, TimeBudgetExhausted | TimeoutError):
        return "time_budget_exhausted"
    return "internal_error"


def public_error(stored: str | None) -> str | None:
    """The code part of agent_runs.error ("code: Type: details")."""
    if not stored:
        return None
    code = stored.split(":", 1)[0]
    return code if code in ERROR_MESSAGES else "internal_error"


log = logging.getLogger(__name__)


def default_owner_id() -> str:
    return f"{socket.gethostname()}-{os.getpid()}-{secrets.token_hex(3)}"


class AtCapacity(Exception):
    """Admission refused: 'capacity' (every team) or 'team_capacity' (the caller's team)."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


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
        *,
        owner_id: str | None = None,
        lease_s: float = 30.0,
        auto_pickup_s: float = 3600.0,
        lease_sm: async_sessionmaker[AsyncSession] | None = None,
    ) -> None:
        self._deps, self._sm, self._pool = deps, sm_app, pool
        # lease bookkeeping (claims, heartbeats) on its own small pool: a busy app pool must
        # not make a heartbeat wait out its own lease
        self._lease_sm = lease_sm or sm_app
        self._bg: set[asyncio.Task[None]] = set()
        self.owner_id = owner_id or default_owner_id()
        self.lease_s, self.auto_pickup_s = lease_s, auto_pickup_s
        self._live: set[UUID] = set()  # runs this process is driving
        self._tasks: dict[UUID, asyncio.Task[None]] = {}
        self._draining = False
        self.prompt_version = prompt_version(deps.registry.specs())

    def _session(self, p: Principal) -> Any:
        return tenant_session(self._sm, tenant_id=p.tenant_id, user_id=p.user_id)

    # ---- queries ---------------------------------------------------------------------------

    def reserve(self, run_id: UUID) -> None:
        """This process drives the run; RunBusy if it already is (a same-process double resume)."""
        if run_id in self._live:
            raise RunBusy(run_id)
        self._live.add(run_id)

    def release(self, run_id: UUID) -> None:
        self._live.discard(run_id)

    @property
    def draining(self) -> bool:
        return self._draining

    async def _call(self, sql: str, **params: Any) -> Any:
        async with tenant_session(self._lease_sm, tenant_id=None, user_id=None) as s:
            return (await s.execute(text(sql), params)).first()

    async def _claim(self, p: Principal, run_id: UUID) -> bool:
        """Claim one of the caller's team's runs (claim_run checks the tenant, migration 0027)."""
        async with tenant_session(self._lease_sm, tenant_id=p.tenant_id, user_id=p.user_id) as s:
            ok = await s.scalar(
                text("select agent.claim_run(:r, :o, :l)"),
                {"r": run_id, "o": self.owner_id, "l": self._lease()},
            )
        return bool(ok)

    def _lease(self) -> int:
        return max(1, round(self.lease_s))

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

    async def sweep(self, older_than_s: float | None = None) -> int:
        """Orphans too old for automatic pickup wait for their user ('interrupted')."""
        age = self.auto_pickup_s if older_than_s is None else older_than_s
        row = await self._call(
            "select agent.park_old_orphans(make_interval(secs => :s)) as n", s=age
        )
        return int(row.n or 0)

    async def claim_next(self) -> bool:
        """Claim the oldest recent orphan or queued run and drive it to the end (no client is
        attached; its events still go to agent_events). False when there is none."""
        if self._draining:
            return False
        row = await self._call(
            "select * from agent.claim_next_run(:o, :l, make_interval(secs => :a))",
            o=self.owner_id,
            l=self._lease(),
            a=self.auto_pickup_s,
        )
        if row is None:
            return False
        p = Principal(UUID(str(row.user_id)), UUID(str(row.tenant_id)), Role(row.role), "session")
        run_id = UUID(str(row.id))
        if self._draining:  # shutdown began while we claimed it: hand it straight back
            await self._release_lease(run_id, "queued")
            return False
        try:
            self.reserve(run_id)
        except RunBusy:
            return True  # already ours here
        log.info("picked up run %s (its previous owner stopped)", run_id)
        try:
            async for _ in self._drive(p, run_id, None, bool(row.eval_mode), None):
                pass
        except BaseException:
            self._release_unstarted(run_id)
            raise
        return True

    async def tail(self, p: Principal, run_id: UUID, after: int = 0) -> AsyncIterator[Any]:
        """Follow a run driven elsewhere, from agent_events, until it finishes or nobody is
        driving it any more."""
        quiet, delay = 0, 0.25
        while True:
            new = await self.events(p, run_id, after)
            for ev in new:
                after = ev.seq
                yield ev
                if ev.type == "run_finished":
                    return
            async with self._session(p) as s:
                row = (
                    await s.execute(
                        text(
                            "select status, lease_until > now() as leased from agent_runs "
                            "where id = :r"
                        ),
                        {"r": run_id},
                    )
                ).first()
            if row is None:
                return
            idle = row.status != "running" or not row.leased
            quiet = quiet + 1 if idle and not new else 0
            if quiet >= 2:  # nobody drives it and nothing new arrived: stop following
                return
            await asyncio.sleep(delay)
            delay = min(1.0, delay * 1.5) if not new else 0.25

    async def drain(self) -> None:
        """Graceful shutdown: stop driving and hand every live run back as 'queued', so another
        process continues it at once (instead of waiting for the lease to expire)."""
        self._draining = True
        tasks = list(self._tasks.values())
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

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
        caps: tuple[int, int] | None = None,
    ) -> AsyncIterator[Any]:
        """`caps` (total, per team): admission is checked in the run's own insert transaction,
        one at a time, so a burst can't overshoot them (AtCapacity)."""
        history = []
        if conversation_id is not None:  # before the transaction: it may call the LLM
            ctx = ConversationContext(self._deps.llm, self._deps.context_budget_tokens)
            history = await ctx.history(self._sm, p, conversation_id)
        async with self._session(p) as s:
            if caps is not None:
                verdict = await s.scalar(
                    text("select agent.admit_run(:n, :t)"), {"n": caps[0], "t": caps[1]}
                )
                if verdict is not None:
                    raise AtCapacity(verdict)
            run_id = UUID(
                str(
                    await s.scalar(
                        text(
                            "insert into agent_runs (tenant_id, user_id, conversation_id, "
                            "question, status, eval_mode, history, prompt_version, owner_id, "
                            "lease_until, heartbeat_at) values (:t, :u, :c, :q, 'running', :e, "
                            "cast(:h as jsonb), :pv, :o, now() + make_interval(secs => :l), "
                            "now()) returning id"
                        ),
                        {
                            "t": p.tenant_id,
                            "u": p.user_id,
                            "c": conversation_id,
                            "q": question,
                            "e": eval_mode,
                            "h": json.dumps(history),
                            "pv": self.prompt_version,
                            "o": self.owner_id,
                            "l": self._lease(),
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
        # created already leased to us (in the admission transaction): no executor can take it
        # between its insert and our claim, as one could when it was created 'queued'
        self.reserve(run_id)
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
        """Continue a run from its checkpoint, or attach to it if it's being driven already
        (here or by another process): one driver per run, every caller sees the events."""
        async with self._session(p) as s:
            row = (
                await s.execute(
                    text("select status, eval_mode from agent_runs where id = :r"), {"r": run_id}
                )
            ).first()
        if row is None or row.status not in RESUMABLE:
            raise LookupError("no resumable run with that id")
        attach = run_id in self._live or not await self._claim(p, run_id)
        if not attach:
            try:
                self.reserve(run_id)
            except RunBusy:  # a concurrent resume here claimed it too (same owner): follow it
                attach = True
        if attach:
            async for ev in self.tail(p, run_id):
                yield ev
            return
        command: Command[Any] | None = (
            Command(resume=resume_value) if resume_value is not None else None
        )
        try:
            async for ev in self._drive(p, run_id, command, row.eval_mode, None):
                yield ev
        except BaseException:
            self._release_unstarted(run_id)
            raise

    def _release_unstarted(self, run_id: UUID) -> None:
        """Failed before its task existed: give the run up (lease and local claim), so another
        attempt can drive it. Once the task runs, its own `finally` does this."""
        if run_id not in self._tasks:
            self.release(run_id)
            t = asyncio.get_running_loop().create_task(self._release_lease(run_id, "keep"))
            self._bg.add(t)
            t.add_done_callback(self._bg.discard)

    async def _release_lease(self, run_id: UUID, status: str) -> None:
        try:
            await self._call(
                "select agent.release_run(:r, :o, :s)", r=run_id, o=self.owner_id, s=status
            )
        except Exception:  # best effort: an unreleased lease simply expires
            log.warning("could not release run %s", run_id, exc_info=True)

    async def _initial_input(self, p: Principal, run_id: UUID) -> dict[str, Any]:
        """A queued run that never reached its first checkpoint starts from its question."""
        async with self._session(p) as s:
            row = (
                await s.execute(
                    text("select question, history, eval_mode from agent_runs where id = :r"),
                    {"r": run_id},
                )
            ).one()
        return {"question": row.question, "history": row.history, "eval_mode": row.eval_mode}

    async def _heartbeat(self, run_id: UUID, drive: asyncio.Task[None]) -> None:
        """Renew the lease; if another process took the run over, stop driving it."""
        while True:
            await asyncio.sleep(self.lease_s / 3)
            try:
                row = await self._call(
                    "select agent.heartbeat_run(:r, :o, :l) as ok",
                    r=run_id,
                    o=self.owner_id,
                    l=self._lease(),
                )
            except Exception:  # a DB blip: try again next beat (the lease has slack)
                log.warning("heartbeat failed for run %s", run_id, exc_info=True)
                continue
            if not row.ok:
                log.warning("lost the lease on run %s; stopping", run_id)
                drive.cancel()
                return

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
            RUNS_IN_FLIGHT.inc()
            me = asyncio.current_task()
            beat = asyncio.create_task(self._heartbeat(run_id, me)) if me else None

            def stop_beat() -> None:
                if beat is not None:
                    beat.cancel()

            inp = graph_input
            try:
                if first is not None:
                    await emit(first[0], **first[1])
                async with self._pool.connection() as conn:
                    await conn.execute(
                        "select set_config('app.tenant_id', %s, false), "
                        "set_config('app.user_id', %s, false)",
                        (str(p.tenant_id), str(p.user_id)),
                    )
                    saver = AsyncPostgresSaver(conn)
                    if (
                        inp is None
                        and await saver.aget_tuple(run_config(str(run_id), None, p)) is None
                    ):
                        inp = await self._initial_input(p, run_id)  # queued, never started
                    graph = build_graph(deps, saver)
                    # durability="sync": a step's checkpoint is committed before the next step
                    # starts (the default writes it in the background, so a crash could lose it)
                    with get_tracer("filing_analyst.agent").start_as_current_span(
                        "agent.run", attributes={"fa.run_id": str(run_id), "fa.eval": eval_mode}
                    ):
                        out = await graph.ainvoke(
                            inp,
                            run_config(str(run_id), emit, p, eval_mode),
                            durability="sync",
                        )
                # the graph is done: stop renewing before the final status is written, or a
                # beat that sees it would think the lease was lost and cancel the finish
                stop_beat()
                status, usage = await self._finish(p, run_id, out, time.monotonic() - started)
                AGENT_RUNS.labels(status).inc()
                AGENT_SECONDS.observe(time.monotonic() - started)
                await emit(
                    "run_finished",
                    status=status,
                    steps=int(usage.get("steps", 0)),
                    tokens=int(usage.get("tokens", 0)),
                )
                await self._release_lease(run_id, "keep")
            except asyncio.CancelledError:
                # killed or lease lost: keep the lease (it expires, then anyone resumes from the
                # checkpoint); draining: hand it back now for another process to continue
                if self._draining:
                    await self._release_lease(run_id, "queued")
                raise
            except Exception as exc:  # a failed run is recorded, never silently lost
                stop_beat()
                code = error_code(exc)
                log.exception("run %s failed (%s)", run_id, code)
                async with self._session(p) as s:
                    mine = await s.scalar(
                        text(
                            "update agent_runs set status = 'failed', error = :e, "
                            "finished_at = now() where id = :r and owner_id = :o returning 1"
                        ),
                        {
                            "e": f"{code}: {type(exc).__name__}: {exc}"[:500],
                            "r": run_id,
                            "o": self.owner_id,
                        },
                    )
                if mine is None:  # another process drives it now: its outcome stands
                    log.warning("run %s failed here after its lease moved on", run_id)
                else:
                    await emit("error", code=code, message=ERROR_MESSAGES[code])
                    await emit("run_finished", status="failed")
                    await self._release_lease(run_id, "keep")
            finally:
                RUNS_IN_FLIGHT.dec()
                stop_beat()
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
