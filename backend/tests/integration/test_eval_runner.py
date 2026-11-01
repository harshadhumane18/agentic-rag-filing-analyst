from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from filing_analyst.answers.schema import Answer, Claim
from filing_analyst.auth.principal import Principal
from filing_analyst.db.tenant import tenant_session
from filing_analyst.evals.golden import NumericExpected, Question
from filing_analyst.evals.pipeline import PipelineOutput, RetrievedChunk
from filing_analyst.evals.runner import RunDeps, config_hash, run_eval
from filing_analyst.llm.config import RouteConfig
from filing_analyst.llm.errors import ErrorKind, PinnedRouteUnavailableError

SM = async_sessionmaker[AsyncSession]
PINS = {
    "reasoning": RouteConfig(provider="groq", model="big"),
    "judge": RouteConfig(provider="groq", model="big"),
    "judge_secondary": RouteConfig(provider="ollama", model="small"),
}


def questions(n: int) -> list[Question]:
    return [
        Question.model_validate(
            {
                "id": f"lookup-{i:03d}",
                "type": "lookup",
                "question": f"Question {i}?",
                "expected": NumericExpected(value=Decimal(100 + i), unit="USD"),
            }
        )
        for i in range(1, n + 1)
    ]


class FakePipeline:
    name = "fake"

    def __init__(self, fail_on: str | None = None, malformed_on: str | None = None) -> None:
        self.asked: list[str] = []
        self.fail_on, self.malformed_on = fail_on, malformed_on
        self.chat_kwargs: dict[str, Any] = {}

    def config(self) -> dict[str, Any]:
        return {"pipeline": "fake", "prompt": "p1"}

    async def retrieve(self, q: Question, principal: Principal | None) -> list[RetrievedChunk]:
        return []

    async def answer(self, q: Question, principal: Principal | None) -> PipelineOutput:
        if q.id == self.fail_on:
            self.fail_on = None
            raise PinnedRouteUnavailableError([])
        if q.id == self.malformed_on:  # the pinned model answers, but unusably, every time
            attempt = ("ollama", "m", ErrorKind.MALFORMED)
            raise PinnedRouteUnavailableError([attempt, attempt])
        self.asked.append(q.id)
        value = 100 + int(q.id[-3:])
        answer = Answer(
            answer_markdown=f"${value}",
            claims=[Claim(text=f"${value}", kind="numeric")],
            confidence=1,
            abstained=False,
            final_claim=0,  # numbers are graded on the final claim
        )
        return PipelineOutput(answer, [], 1, 10, None, 5)


class NoJudge:
    async def chat(self, *a: Any, **k: Any) -> Any:
        raise AssertionError("numeric smoke questions need no judge")


def deps(worker: SM, app: SM) -> RunDeps:
    return RunDeps(
        sm_worker=worker,
        sm_app=app,
        judge_client=NoJudge(),
        pins=PINS,  # type: ignore[arg-type]
        golden_version="v1",
        golden_hash="g1",
    )


async def test_resume_skips_scored_questions_and_keeps_pins(
    worker_sessionmaker: SM, app_sessionmaker: SM
) -> None:
    pipe = FakePipeline(fail_on="lookup-004")
    qs = questions(6)
    run_id = await run_eval(
        "smoke", pipe, questions=qs, deps=deps(worker_sessionmaker, app_sessionmaker), judge=False
    )
    async with tenant_session(worker_sessionmaker, tenant_id=None, user_id=None) as s:
        status = (
            await s.execute(text("select status from eval_runs where id = :r"), {"r": run_id})
        ).scalar()
        scored = (
            await s.execute(
                text("select count(*) from eval_results where run_id = :r and status='scored'"),
                {"r": run_id},
            )
        ).scalar()
    assert (status, scored, pipe.asked) == (
        "running",
        3,
        ["lookup-001", "lookup-002", "lookup-003"],
    )

    pipe2 = FakePipeline()
    again = await run_eval(
        "smoke",
        pipe2,
        questions=qs,
        deps=deps(worker_sessionmaker, app_sessionmaker),
        run_id=run_id,
        judge=False,
    )
    assert again == run_id and pipe2.asked == ["lookup-004", "lookup-005", "lookup-006"]
    async with tenant_session(worker_sessionmaker, tenant_id=None, user_id=None) as s:
        row = (
            await s.execute(
                text("select status, pins, summary from eval_runs where id = :r"), {"r": run_id}
            )
        ).one()
    assert row.status == "done" and row.pins["reasoning"] == {"provider": "groq", "model": "big"}
    assert (
        row.summary["overall"]["correct"]["value"] == 1.0
        and row.summary["overall"]["correct"]["n"] == 6
    )


async def test_resume_rejects_changed_config(worker_sessionmaker: SM, app_sessionmaker: SM) -> None:
    pipe = FakePipeline(fail_on="lookup-002")
    run_id = await run_eval(
        "smoke",
        pipe,
        questions=questions(3),
        deps=deps(worker_sessionmaker, app_sessionmaker),
        judge=False,
    )
    changed = FakePipeline()
    changed.config = lambda: {"pipeline": "fake", "prompt": "p2"}  # type: ignore[method-assign]
    with pytest.raises(ValueError, match="config"):
        await run_eval(
            "smoke",
            changed,
            questions=questions(3),
            deps=deps(worker_sessionmaker, app_sessionmaker),
            run_id=run_id,
            judge=False,
        )


def test_config_hash_sensitivity() -> None:
    base = config_hash({"prompt": "p1"}, "g1", PINS, "full", "c1")
    assert base == config_hash({"prompt": "p1"}, "g1", PINS, "full", "c1")
    assert base != config_hash({"prompt": "p2"}, "g1", PINS, "full", "c1")
    assert base != config_hash({"prompt": "p1"}, "g2", PINS, "full", "c1")
    assert base != config_hash({"prompt": "p1"}, "g1", PINS, "smoke", "c1")
    assert base != config_hash({"prompt": "p1"}, "g1", PINS, "full", "c2")  # re-ingested


async def test_malformed_model_output_is_a_question_error_not_a_pause(
    worker_sessionmaker: SM, app_sessionmaker: SM
) -> None:
    """A model that deterministically returns an unusable reply for one question would otherwise
    pause the run on that question forever; it is that question's error (counted as wrong)."""
    pipe = FakePipeline(malformed_on="lookup-002")
    qs = questions(3)
    run_id = await run_eval(
        "smoke", pipe, questions=qs, deps=deps(worker_sessionmaker, app_sessionmaker), judge=False
    )
    async with tenant_session(worker_sessionmaker, tenant_id=None, user_id=None) as s:
        row = (
            await s.execute(
                text("select status, summary from eval_runs where id = :r"), {"r": run_id}
            )
        ).one()
    assert row.status == "done" and row.summary["errors"] == ["lookup-002"]
    assert row.summary["overall"]["correct"]["n"] == 3
