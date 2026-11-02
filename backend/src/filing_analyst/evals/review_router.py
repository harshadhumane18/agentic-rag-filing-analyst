"""Human spot check (spec 13.5): an admin labels a fixed, stratified sample of a run's answers;
judge-vs-human agreement is computed from those labels."""

import hashlib
from collections import defaultdict
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import text

from filing_analyst.api.errors import ApiError
from filing_analyst.auth.principal import Principal, Role, principal_session, require_role
from filing_analyst.evals.golden import Question, load_golden
from filing_analyst.evals.judges import kappa

router = APIRouter(prefix="/api/v1/evals/runs", tags=["review"])
team_admin = require_role(Role.ADMIN)


async def operator_only(request: Request, principal: Principal = Depends(team_admin)) -> Principal:
    """Eval runs span every team's questions: an explicit platform operator, not just a team
    admin (M10)."""
    async with principal_session(request, principal) as s:
        ok = await s.scalar(
            text("select platform_operator from users where id = :u"), {"u": principal.user_id}
        )
    if not ok:
        raise ApiError(403, "forbidden", "Eval review is for platform operators.")
    return principal


class LabelIn(BaseModel):
    question_id: str = Field(max_length=40)
    label: Literal["correct", "wrong"]
    note: str | None = Field(default=None, max_length=1000)


def stratified(questions: list[Question], n: int) -> list[Question]:
    """Round-robin across question types, each type in a fixed hash order: the same run always
    yields the same sample, and every type is represented."""
    by_type: dict[str, list[Question]] = defaultdict(list)
    for q in sorted(questions, key=lambda q: hashlib.sha256(q.id.encode()).hexdigest()):
        by_type[q.type].append(q)
    queues = [by_type[t] for t in sorted(by_type)]
    out: list[Question] = []
    while len(out) < n and any(queues):
        for queue in queues:
            if queue and len(out) < n:
                out.append(queue.pop(0))
    return out


@router.get("")
async def list_runs(
    request: Request, principal: Principal = Depends(operator_only)
) -> list[dict[str, Any]]:
    async with principal_session(request, principal) as s:
        rows = await s.execute(
            text(
                "select id, pipeline, started_at, "
                "summary->'overall'->'correct'->>'value' as correct from eval_runs "
                "where tier = 'full' and status = 'done' order by started_at desc limit 20"
            )
        )
        return [
            {
                "id": str(r.id),
                "pipeline": r.pipeline,
                "started_at": r.started_at.isoformat(),
                "correct": float(r.correct) if r.correct is not None else None,
            }
            for r in rows
        ]


async def _run(s: Any, run_id: UUID) -> Any:
    run = (
        await s.execute(text("select golden_version from eval_runs where id = :r"), {"r": run_id})
    ).first()
    if run is None:
        raise ApiError(404, "not_found", "run not found")
    return run


@router.get("/{run_id}/review-sample")
async def review_sample(
    run_id: UUID,
    request: Request,
    n: int = Query(default=20, ge=1, le=60),
    types: str | None = Query(default=None, description="comma-separated question types"),
    principal: Principal = Depends(operator_only),
) -> list[dict[str, Any]]:
    async with principal_session(request, principal) as s:
        run = await _run(s, run_id)
        results = {
            r.question_id: r
            for r in await s.execute(
                text(
                    "select e.question_id, e.output, e.scores, e.judge, h.label, h.note "
                    "from eval_results e left join human_labels h "
                    "on h.run_id = e.run_id and h.question_id = e.question_id "
                    "where e.run_id = :r and e.status = 'scored'"
                ),
                {"r": run_id},
            )
        }
    wanted = {t.strip() for t in types.split(",")} if types else None
    golden = [
        q
        for q in load_golden(run.golden_version)
        if q.id in results and (wanted is None or q.type in wanted)
    ]
    out = []
    for q in stratified(golden, n):
        r = results[q.id]
        primary = (r.judge or {}).get("primary") or {}
        out.append(
            {
                "question_id": q.id,
                "type": q.type,
                "question": q.question,
                "expected": q.expected.model_dump(mode="json"),
                "answer": (r.output or {}).get("answer"),
                "system_correct": bool((r.scores or {}).get("correct")),
                "judge_rationale": primary.get("rationale"),
                "human_label": r.label,
                "note": r.note,
            }
        )
    return out


@router.post("/{run_id}/labels")
async def label(
    run_id: UUID, body: LabelIn, request: Request, principal: Principal = Depends(operator_only)
) -> dict[str, str]:
    async with principal_session(request, principal) as s:
        await _run(s, run_id)
        await s.execute(
            text(
                "insert into human_labels (run_id, question_id, label, labeler, note) "
                "values (:r, :q, :l, :u, :n) on conflict (run_id, question_id) do update set "
                "label = excluded.label, labeler = excluded.labeler, note = excluded.note, "
                "created_at = now()"
            ),
            {
                "r": run_id,
                "q": body.question_id,
                "l": body.label,
                "u": principal.user_id,
                "n": body.note,
            },
        )
    return {"question_id": body.question_id, "label": body.label}


JUDGE_DECIDED = ("narrative", "team_note")  # where the LLM judge, not code, grades the answer
CALIBRATION_TARGET = 40


def _agreement(human: list[bool], system: list[bool]) -> tuple[float | None, float | None]:
    if not human:
        return None, None
    agree = sum(h == m for h, m in zip(human, system, strict=True)) / len(human)
    return round(agree, 4), round(kappa(system, human), 4)


@router.get("/{run_id}/agreement")
async def agreement(
    run_id: UUID, request: Request, principal: Principal = Depends(operator_only)
) -> dict[str, Any]:
    """How often the automated grade (code or judge) matches the human label."""
    async with principal_session(request, principal) as s:
        rows = (
            await s.execute(
                text(
                    "select h.question_id, h.label = 'correct' as human, "
                    "coalesce((e.scores->>'correct')::boolean, false) as system "
                    "from human_labels h join eval_results e on e.run_id = h.run_id "
                    "and e.question_id = h.question_id where h.run_id = :r"
                ),
                {"r": run_id},
            )
        ).all()
    agree, k = _agreement([r.human for r in rows], [r.system for r in rows])
    decided = [r for r in rows if r.question_id.startswith(JUDGE_DECIDED)]
    j_agree, j_kappa = _agreement([r.human for r in decided], [r.system for r in decided])
    return {
        "n": len(rows),
        "agreement": agree,
        "kappa": k,
        # the judge's own calibration: human labels on the answers it decides
        "judge_decided": {
            "n": len(decided),
            "agreement": j_agree,
            "kappa": j_kappa,
            "target": CALIBRATION_TARGET,
            "status": "ok" if len(decided) >= CALIBRATION_TARGET else "pending",
        },
    }
