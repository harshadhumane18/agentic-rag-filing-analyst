import json
from decimal import Decimal
from typing import Any
from uuid import uuid4

import pytest

from filing_analyst.answers.schema import Answer, ChunkRef, Claim
from filing_analyst.evals.golden import NoteExpected, Question, TextExpected
from filing_analyst.evals.judges import JudgeVerdict, calibrate, in_secondary_sample, judge_answer
from filing_analyst.evals.pipeline import PipelineOutput, RetrievedChunk
from filing_analyst.llm.types import ChatResponse, DataClass


class FakeLlm:
    def __init__(self, payload: Any) -> None:
        self.payload, self.calls = payload, []

    async def chat(self, req: Any, **kw: Any) -> ChatResponse:
        self.calls.append((req, kw))
        content = self.payload if isinstance(self.payload, str) else json.dumps(self.payload)
        return ChatResponse(
            content=content,
            tool_calls=[],
            finish_reason="stop",
            usage=None,
            provider="f",
            model="m",
            latency_ms=1,
        )


def output(text: str) -> PipelineOutput:
    ref = ChunkRef(
        chunk_id=uuid4(), document_id=uuid4(), char_start=0, char_end=5, source_kind="filing"
    )
    ans = Answer(
        answer_markdown=text,
        confidence=0.5,
        abstained=False,
        claims=[Claim(text=text, kind="textual", citations=[ref])],
    )
    return PipelineOutput(
        ans, [RetrievedChunk(ref, "Services revenue grew on subscriptions.", 0.9)], 1, 0, None, 1
    )


NARR = Question.model_validate(
    {
        "id": "narrative-001",
        "type": "narrative",
        "question": "Why did services grow?",
        "expected": TextExpected(reference_answer="Subscriptions.", key_points=["subscriptions"]),
    }
)
NOTE = Question.model_validate(
    {
        "id": "team_note-001",
        "type": "team_note",
        "question": "What margin do we assume?",
        "ask_as_team": "northwind",
        "expected": NoteExpected(key_points=["above 74%"], leak_markers=["74%"]),
    }
)


async def test_judge_contract_and_routing() -> None:
    llm = FakeLlm(
        {"key_points": [True], "faithful": True, "unsupported_claims": [], "rationale": "ok"}
    )
    v = await judge_answer(llm, NARR, output("Subscriptions drove growth."), role="judge")  # type: ignore[arg-type]
    assert v == JudgeVerdict(
        correct=True,
        faithful=True,
        unsupported_claims=frozenset(),
        rationale="ok",
        key_points=(True,),
    )
    req, kw = llm.calls[0]
    assert kw["role"] == "judge" and kw["data_class"] == DataClass.PUBLIC
    prompt = req.messages[-1].content
    assert "Subscriptions." in prompt and "Services revenue grew on subscriptions." in prompt
    await judge_answer(llm, NOTE, output("above 74%"), role="judge_secondary")  # type: ignore[arg-type]
    assert (
        llm.calls[-1][1]["data_class"] == DataClass.PRIVATE
        and llm.calls[-1][1]["role"] == "judge_secondary"
    )


async def test_the_judge_has_room_to_reason_before_its_json() -> None:
    # Reasoning judges (Groq qwen3.8-27b) spent ~560 reasoning tokens on a real verdict;
    # at max_tokens=400 the JSON was never written and Groq returned json_validate_failed.
    llm = FakeLlm(
        {"key_points": [True], "faithful": True, "unsupported_claims": [], "rationale": "ok"}
    )
    await judge_answer(llm, NARR, output("Subscriptions drove growth."), role="judge")  # type: ignore[arg-type]
    req, _ = llm.calls[0]
    assert req.max_tokens == 2000


async def test_unparseable_judge_raises() -> None:
    with pytest.raises(ValueError):
        await judge_answer(FakeLlm("nope"), NARR, output("x"), role="judge")  # type: ignore[arg-type]


def test_secondary_sample_is_deterministic_and_about_a_quarter() -> None:
    ids = [f"lookup-{i:03d}" for i in range(400)]
    picked = [i for i in ids if in_secondary_sample(i)]
    assert picked == [i for i in ids if in_secondary_sample(i)]
    assert 70 <= len(picked) <= 130


def test_calibration_kappa() -> None:
    truth = {f"q{i}": v for i, v in enumerate([True] * 5 + [False] * 5)}
    judged = [True, True, True, True, False, True, False, False, False, False]
    primary = {f"q{i}": JudgeVerdict(v, True, frozenset(), "") for i, v in enumerate(judged)}
    cal = calibrate(primary, truth, {"q0": JudgeVerdict(False, True, frozenset(), "")})
    assert (cal.agreement, round(cal.kappa, 2), cal.n) == (0.8, 0.6, 10)
    assert cal.inter_agreement == 0.0 and cal.inter_n == 1 and cal.disagreements == ["q0"]
    _ = Decimal


def test_needs_judge_code_grades_numbers_and_abstentions() -> None:
    from filing_analyst.evals.golden import AbstainExpected, NumericExpected
    from filing_analyst.evals.judges import JUDGE_CALIBRATION_RATE, needs_judge

    def q(i: int, qtype: str, expected: Any) -> Question:
        return Question.model_validate(
            {
                "id": f"{qtype}-{i:03d}",
                "type": qtype,
                "question": "What happened?",
                "expected": expected,
            }
        )

    text = TextExpected(reference_answer="r", key_points=["k"])
    assert needs_judge(q(1, "narrative", text), "smoke") and needs_judge(
        q(1, "narrative", text), "full"
    )
    abstain = AbstainExpected(reason="advice")
    assert not any(needs_judge(q(i, "unanswerable", abstain), "full") for i in range(1, 100))
    numeric = [q(i, "lookup", NumericExpected(value=1, unit="USD")) for i in range(1, 501)]
    assert not any(needs_judge(x, "smoke") for x in numeric)
    share = sum(needs_judge(x, "full") for x in numeric) / len(numeric)
    assert abs(share - JUDGE_CALIBRATION_RATE / 100) < 0.08  # a stable calibration sample


async def test_provider_rejecting_invalid_json_is_an_unparseable_verdict() -> None:
    from filing_analyst.llm.errors import ErrorKind, ProviderError

    class Rejecting:
        async def chat(self, req: Any, **kw: Any) -> ChatResponse:
            raise ProviderError("groq", ErrorKind.BAD_REQUEST, 400, detail="json_validate_failed")

    with pytest.raises(ValueError, match="invalid JSON"):  # the runner records 'error' and moves on
        await judge_answer(Rejecting(), NARR, output("x"), role="judge")  # type: ignore[arg-type]


NARR5 = Question.model_validate(
    {
        "id": "narrative-002",
        "type": "narrative",
        "question": "What drove the margin change?",
        "expected": TextExpected(
            reference_answer="r", key_points=["price", "mix", "freight", "labor", "fx"]
        ),
    }
)


def verdict(points: list[bool]) -> dict[str, Any]:
    return {"key_points": points, "faithful": True, "unsupported_claims": [], "rationale": "r"}


async def test_text_answers_are_graded_per_key_point() -> None:
    v = await judge_answer(
        FakeLlm(verdict([True, True, True, False, False])), NARR5, output("x"), role="judge"
    )  # type: ignore[arg-type]
    assert v.key_points == (True, True, True, False, False) and v.correct is True  # 3/5 = 0.6
    assert v.judgement().coverage == pytest.approx(0.6)
    v = await judge_answer(
        FakeLlm(verdict([True, True, False, False, False])), NARR5, output("x"), role="judge"
    )  # type: ignore[arg-type]
    assert v.correct is False


async def test_a_key_point_list_of_the_wrong_length_is_unparseable() -> None:
    with pytest.raises(ValueError, match="key points"):
        await judge_answer(FakeLlm(verdict([True, False])), NARR5, output("x"), role="judge")  # type: ignore[arg-type]


async def test_the_key_point_prompt_is_anchored_and_numbered() -> None:
    llm = FakeLlm(verdict([True] * 5))
    await judge_answer(llm, NARR5, output("x"), role="judge")  # type: ignore[arg-type]
    system, user = (m.content for m in llm.calls[0][0].messages)
    assert "Example" in system and '"key_points"' in system
    assert "1. price" in user and "5. fx" in user
