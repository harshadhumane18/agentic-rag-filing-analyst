"""Agent API (spec 15): streaming ask, runs, approvals and citation sources."""

import asyncio
import time
from collections.abc import AsyncIterator
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import text

from filing_analyst import audit
from filing_analyst.agent.approvals import decide
from filing_analyst.agent.deps import AgentDeps
from filing_analyst.agent.events import to_sse
from filing_analyst.agent.runner import RESUMABLE, AgentRunner, AtCapacity, public_error
from filing_analyst.api.errors import ApiError
from filing_analyst.api.rate_limit import ask_limit, check_rate, too_many
from filing_analyst.audit import client_ip
from filing_analyst.auth.principal import (
    Principal,
    Role,
    get_principal,
    principal_session,
    require_role,
    require_scope,
)
from filing_analyst.config import Settings
from filing_analyst.metrics import STREAM_SECONDS

router = APIRouter(prefix="/api/v1", tags=["agent"])
SSE_HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
ASK_LIMIT = ask_limit()


class AskBody(BaseModel):
    question: str = Field(min_length=1, max_length=2_000)
    conversation_id: UUID | None = None


class ResumeBody(BaseModel):
    approved: bool | None = Field(default=None, description="An inline approval decision")
    job_id: str | None = None


def _runner(request: Request) -> AgentRunner:
    runner: AgentRunner | None = getattr(request.app.state, "agent_runner", None)
    if runner is None:
        raise ApiError(503, "agent_unavailable", "the research agent is not running")
    return runner


def _deps(request: Request) -> AgentDeps:
    deps: AgentDeps | None = getattr(request.app.state, "agent_deps", None)
    if deps is None:
        raise ApiError(503, "agent_unavailable", "the research agent is not running")
    return deps


PING = ": ping\n\n"  # an SSE comment: clients ignore it, idle-timeout proxies see traffic


def _stream(
    request: Request,
    events: AsyncIterator[Any],
    headers: dict[str, str] | None = None,
    first: Any | None = None,
) -> StreamingResponse:
    ping_s: float = request.app.state.settings.sse_ping_s

    async def body() -> AsyncIterator[str]:
        started = time.monotonic()
        if first is not None:
            yield to_sse(first)
        it = aiter(events)
        nxt: asyncio.Task[Any] | None = None
        try:
            while True:
                if nxt is None:
                    nxt = asyncio.ensure_future(anext(it))
                done, _ = await asyncio.wait({nxt}, timeout=ping_s)
                if not done:
                    yield PING  # a long tool call or LLM turn: keep the connection open
                    continue
                try:
                    ev = nxt.result()
                except StopAsyncIteration:
                    return
                nxt = None
                yield to_sse(ev)
        finally:
            if nxt is not None:
                nxt.cancel()
            STREAM_SECONDS.observe(time.monotonic() - started)

    return StreamingResponse(
        body(), media_type="text/event-stream", headers={**SSE_HEADERS, **(headers or {})}
    )


def capacity_error(code: str) -> ApiError:
    if code == "capacity":
        return ApiError(
            503,
            "capacity",
            "The analyst is at capacity right now. Try again in a few seconds.",
            headers={"Retry-After": "5"},
        )
    return ApiError(
        429,
        "team_capacity",
        "Your team has several questions running. Try again in a few seconds.",
        headers={"Retry-After": "5"},
    )


def caps(request: Request) -> tuple[int, int]:
    settings: Settings = request.app.state.settings
    return settings.max_concurrent_runs, settings.max_concurrent_runs_per_team


async def _check_capacity(request: Request, principal: Principal) -> None:
    """Refuse before any work when the API is visibly at capacity (M11): a polite 503/429
    with Retry-After instead of a 30-second pool timeout for everyone. Only a pre-check: the
    binding one is the runner's admission, in the run's insert transaction."""
    total, team = caps(request)
    async with principal_session(request, principal) as s:
        row = (await s.execute(text("select total, team from agent.active_runs()"))).one()
    if row.total >= total:
        raise capacity_error("capacity")
    if row.team >= team:
        raise capacity_error("team_capacity")


@router.post("/ask", response_class=StreamingResponse)
async def ask(
    body: AskBody, request: Request, principal: Principal = Depends(ASK_LIMIT)
) -> StreamingResponse:
    """Run the research agent; streams AgentEvents as Server-Sent Events. The run continues
    (and stays inspectable via /runs/{id}) even if the client disconnects."""
    require_scope(principal, "ask")
    await _check_capacity(request, principal)
    runner = _runner(request)
    async with principal_session(request, principal) as s:
        if body.conversation_id is not None:
            found = await s.scalar(
                text("select 1 from conversations where id = :i"), {"i": body.conversation_id}
            )
            if found is None:
                raise ApiError(404, "not_found", "conversation not found")
            conversation = body.conversation_id
        else:
            conversation = await s.scalar(
                text(
                    "insert into conversations (tenant_id, user_id, title) values (:t, :u, :ti) "
                    "returning id"
                ),
                {
                    "t": principal.tenant_id,
                    "u": principal.user_id,
                    "ti": body.question[:60],
                },
            )
        await s.execute(
            text("update conversations set updated_at = now() where id = :i"), {"i": conversation}
        )
    events = runner.start(principal, body.question, UUID(str(conversation)), caps=caps(request))
    try:
        first = await anext(events)  # run_started: the run exists, its id can go in a header
    except AtCapacity as exc:
        if body.conversation_id is None:  # don't leave an empty conversation behind
            async with principal_session(request, principal) as s:
                await s.execute(
                    text("delete from conversations where id = :i"), {"i": conversation}
                )
        raise capacity_error(exc.code) from exc
    headers = {"X-Conversation-Id": str(conversation), "X-Run-Id": str(first.run_id)}
    return _stream(request, events, headers, first=first)


@router.get("/runs/{run_id}")
async def get_run(
    run_id: UUID, request: Request, principal: Principal = Depends(get_principal)
) -> dict[str, Any]:
    async with principal_session(request, principal) as s:
        r = (
            await s.execute(
                text(
                    "select id, conversation_id, question, status, steps_used, tokens_in, "
                    "tokens_out, cost_usd, latency_ms, answer, error, created_at, finished_at "
                    "from agent_runs where id = :i"
                ),
                {"i": run_id},
            )
        ).first()
    if r is None:
        raise ApiError(404, "not_found", "run not found")
    return {
        "id": str(r.id),
        "conversation_id": str(r.conversation_id) if r.conversation_id else None,
        "question": r.question,
        "status": r.status,
        "usage": {
            "steps": r.steps_used,
            "tokens_in": r.tokens_in,
            "tokens_out": r.tokens_out,
            "cost_usd": str(r.cost_usd) if r.cost_usd is not None else None,
            "latency_ms": r.latency_ms,
        },
        "answer": r.answer,
        "error": public_error(r.error),  # the details are for operators (logs, the row)
        "created_at": r.created_at.isoformat(),
        "finished_at": r.finished_at.isoformat() if r.finished_at else None,
    }


@router.get("/runs/{run_id}/events")
async def get_run_events(
    run_id: UUID,
    request: Request,
    after: int = Query(default=0, ge=0),
    principal: Principal = Depends(get_principal),
) -> list[dict[str, Any]]:
    """Events after `after` (an SSE `id`), for reconnecting clients."""
    return [
        e.model_dump(mode="json") for e in await _runner(request).events(principal, run_id, after)
    ]


@router.post("/runs/{run_id}/resume", response_class=StreamingResponse)
async def resume_run(
    run_id: UUID, body: ResumeBody, request: Request, principal: Principal = Depends(get_principal)
) -> StreamingResponse:
    """Continue an interrupted run from its last checkpoint, or deliver an inline approval."""
    runner = _runner(request)
    status = await runner.status(principal, run_id)
    if status is None:
        raise ApiError(404, "not_found", "run not found")
    if status not in RESUMABLE:
        raise ApiError(409, "not_resumable", f"run is {status}")
    settings: Settings = request.app.state.settings
    wait = await check_rate(
        request.app.state.sessionmaker,
        principal,
        "resume",
        per_user=settings.rate_resume_per_user_per_min,
        per_team=settings.rate_resume_per_team_per_min,
    )
    if wait:
        raise too_many(wait)
    # one driver per run (a lease): resuming a run that is already being driven attaches to it
    value = None if body.approved is None else {"approved": body.approved, "job_id": body.job_id}
    return _stream(request, runner.resume(principal, run_id, value), {"X-Run-Id": str(run_id)})


@router.get("/approvals")
async def list_approvals(
    request: Request,
    status: Literal["pending", "approved", "rejected"] | None = None,
    principal: Principal = Depends(get_principal),
) -> list[dict[str, Any]]:
    async with principal_session(request, principal) as s:
        rows = await s.execute(
            text(
                "select id, run_id, requested_by, tool, args, status, decided_by, decided_at, "
                "job_id, created_at from approvals where (cast(:s as text) is null or status = :s) "
                "order by created_at desc limit 200"
            ),
            {"s": status},
        )
        return [
            {
                "id": str(r.id),
                "run_id": str(r.run_id) if r.run_id else None,
                "requested_by": str(r.requested_by),
                "tool": r.tool,
                "args": r.args,
                "status": r.status,
                "decided_by": str(r.decided_by) if r.decided_by else None,
                "decided_at": r.decided_at.isoformat() if r.decided_at else None,
                "job_id": str(r.job_id) if r.job_id else None,
                "created_at": r.created_at.isoformat(),
            }
            for r in rows
        ]


async def _decide(
    request: Request, principal: Principal, approval_id: UUID, approve: bool
) -> dict[str, Any]:
    try:
        d = await decide(_deps(request), principal, approval_id, approve)
    except LookupError as exc:
        raise ApiError(409, "not_pending", str(exc)) from exc
    async with principal_session(request, principal) as s:
        await audit.record(
            s, f"approval.{'approve' if approve else 'reject'}", tenant_id=principal.tenant_id,
            actor=principal.user_id, target=str(approval_id), ip=client_ip(request),
        )  # fmt: skip
    return {
        "id": str(d.approval_id),
        "status": d.status,
        "job_id": str(d.job_id) if d.job_id else None,
    }


@router.post("/approvals/{approval_id}/approve")
async def approve(
    approval_id: UUID, request: Request, principal: Principal = Depends(require_role(Role.ADMIN))
) -> dict[str, Any]:
    return await _decide(request, principal, approval_id, True)


@router.post("/approvals/{approval_id}/reject")
async def reject(
    approval_id: UUID, request: Request, principal: Principal = Depends(require_role(Role.ADMIN))
) -> dict[str, Any]:
    return await _decide(request, principal, approval_id, False)


@router.get("/sources/chunks/{chunk_id}")
async def source_chunk(
    chunk_id: UUID, request: Request, principal: Principal = Depends(get_principal)
) -> dict[str, Any]:
    """The cited passage, for the citation viewer (RLS: filings, or the caller's team notes)."""
    async with principal_session(request, principal) as s:
        r = (
            await s.execute(
                text(
                    "select c.id, c.text, c.char_start, c.char_end, c.source_kind, c.kind, "
                    "d.id as document_id, d.title, d.filing_accession from chunks c "
                    "join documents d on d.id = c.document_id where c.id = :i"
                ),
                {"i": chunk_id},
            )
        ).first()
    if r is None:
        raise ApiError(404, "not_found", "source not found")
    return {
        "id": str(r.id),
        "document_id": str(r.document_id),
        "document_title": r.title,
        "filing_accession": r.filing_accession,
        "source_kind": r.source_kind,
        "label": "Team note" if r.source_kind == "team_note" else "SEC filing",
        "kind": r.kind,
        "text": r.text,
        "char_start": r.char_start,
        "char_end": r.char_end,
    }


@router.get("/sources/facts/{fact_id}")
async def source_fact(
    fact_id: UUID, request: Request, principal: Principal = Depends(get_principal)
) -> dict[str, Any]:
    async with principal_session(request, principal) as s:
        r = (
            await s.execute(
                text(
                    "select x.id, x.cik, c.ticker::text as ticker, x.concept, x.unit, x.value, "
                    "x.period_start, x.period_end, x.fiscal_year, x.fiscal_period, x.form, "
                    "x.accession, x.filed from xbrl_facts x join companies c on c.cik = x.cik "
                    "where x.id = :i"
                ),
                {"i": fact_id},
            )
        ).first()
    if r is None:
        raise ApiError(404, "not_found", "fact not found")
    return {
        "id": str(r.id),
        "ticker": r.ticker,
        "concept": r.concept,
        "unit": r.unit,
        "value": str(r.value),
        "period_start": r.period_start.isoformat() if r.period_start else None,
        "period_end": r.period_end.isoformat(),
        "fiscal_year": r.fiscal_year,
        "fiscal_period": r.fiscal_period,
        "form": r.form,
        "accession": r.accession,
        "filed": r.filed.isoformat(),
    }
