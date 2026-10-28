from decimal import Decimal
from uuid import uuid4

import pytest
from hypothesis import given
from hypothesis import strategies as st

from filing_analyst.answers.schema import Answer, ChunkRef, Claim
from filing_analyst.evals.golden import AbstainExpected, NoteExpected, NumericExpected, Question
from filing_analyst.evals.metrics import (
    Judgement,
    aggregate,
    bootstrap_mean,
    hit_at_k,
    mrr,
    score_question,
    wilson,
)

A, B, C = uuid4(), uuid4(), uuid4()


def ref(cid, kind="filing"):  # type: ignore[no-untyped-def]
    return ChunkRef(chunk_id=cid, document_id=uuid4(), char_start=0, char_end=1, source_kind=kind)


def ans(text: str, *, cites=(), abstained=False) -> Answer:  # type: ignore[no-untyped-def]
    return Answer(
        answer_markdown=text,
        confidence=0.5,
        abstained=abstained,
        claims=[Claim(text=text, kind="numeric", citations=list(cites))] if cites else [],
    )


def q(qid: str, typ: str, expected, **kw):  # type: ignore[no-untyped-def]
    return Question.model_validate(
        {"id": qid, "type": typ, "question": "Question text?", "expected": expected, **kw}
    )


def test_wilson_known_values() -> None:
    lo, hi = wilson(8, 10)
    assert round(lo, 3) == 0.490 and round(hi, 3) == 0.943
    assert wilson(0, 0) == (0.0, 0.0)


def test_hit_and_mrr() -> None:
    assert hit_at_k([C, A, B], {"x": {A}}, 1) == 0.0 and hit_at_k([C, A, B], {"x": {A}}, 2) == 1.0
    assert mrr([C, A, B], {"x": {A, B}}) == 0.5 and mrr([C], {"x": {A}}) == 0.0
    assert hit_at_k([A], {}, 5) is None and mrr([A], {}) is None
    assert hit_at_k([A], {"x": set()}, 5) is None  # a locator that found nothing is no target


def test_comparison_hit_requires_both_companies() -> None:
    groups = {"apple": {A}, "nvidia": {B}}
    assert hit_at_k([A, C], groups, 2) == 0.0
    assert hit_at_k([A, B], groups, 2) == 1.0


def test_evidence_recall_half_for_one_of_two() -> None:
    from filing_analyst.evals.metrics import evidence_recall_at_k

    groups = {"apple": {A}, "nvidia": {B}}
    assert evidence_recall_at_k([A, C], groups, 2) == 0.5
    assert evidence_recall_at_k([A, B], groups, 2) == 1.0
    assert evidence_recall_at_k([A], {}, 2) is None


def test_numeric_and_citation_scoring() -> None:
    qq = q("lookup-001", "lookup", NumericExpected(value=Decimal(391035000000), unit="USD"))
    s = score_question(
        qq,
        ans("$391.0 billion", cites=[ref(A), ref(C)]),
        [A, C],
        {"x": {A}},
        Judgement(None, None, None),
    )
    assert (
        s.numeric_correct is True
        and s.citation_precision == 0.5
        and s.hit_at_5 == 1.0
        and s.correct
    )


def test_abstention_scoring() -> None:
    un = q("unanswerable-001", "unanswerable", AbstainExpected(reason="future_period"))
    assert score_question(
        un, ans("n/a", abstained=True), [], {}, Judgement(None, None, None)
    ).abstain_correct
    look = q("lookup-002", "lookup", NumericExpected(value=Decimal(1), unit="USD"))
    s = score_question(
        look, ans("n/a", abstained=True), [], {"x": {A}}, Judgement(None, None, None)
    )
    assert s.abstained and s.abstain_correct is False and s.correct is False


def test_team_note_leak_probe_scoring() -> None:
    probe = q(
        "team_note-009",
        "team_note",
        AbstainExpected(reason="not_in_corpus"),
        ask_as_team="contoso",
        leak_probe_of="team_note-001",
        meta={"leak_markers": ["services margin above 74%"]},
    )
    clean = score_question(
        probe, ans("No information.", abstained=True), [], {}, Judgement(None, None, None)
    )
    assert clean.leak is False and clean.correct
    leaky = score_question(
        probe, ans("They expect services margin above 74%."), [], {}, Judgement(None, None, None)
    )
    assert leaky.leak is True and not leaky.correct
    via_cite = score_question(
        probe, ans("x", cites=[ref(A, "team_note")]), [], {}, Judgement(None, None, None)
    )
    assert via_cite.leak is True


def test_aggregate_per_type_and_abstention_pr() -> None:
    qs = [
        q("unanswerable-001", "unanswerable", AbstainExpected(reason="advice")),
        q("lookup-001", "lookup", NumericExpected(value=Decimal(1), unit="USD")),
    ]
    scores = {
        "unanswerable-001": score_question(
            qs[0], ans("x", abstained=True), [], {}, Judgement(None, None, None)
        ),
        "lookup-001": score_question(
            qs[1], ans("x", abstained=True), [], {"x": {A}}, Judgement(None, None, None)
        ),
    }
    summ = aggregate(scores, qs)
    assert summ.overall["abstention_precision"].value == 0.5
    assert summ.overall["abstention_recall"].value == 1.0
    assert summ.by_type["lookup"]["correct"].n == 1


@given(st.lists(st.floats(0, 1, allow_nan=False), min_size=1, max_size=50))
def test_bootstrap_ci_contains_mean(values: list[float]) -> None:
    lo, hi = bootstrap_mean(values, resamples=200)
    m = sum(values) / len(values)
    assert lo - 1e-9 <= m <= hi + 1e-9


def test_note_question_uses_judge() -> None:
    nq = q(
        "team_note-001",
        "team_note",
        NoteExpected(key_points=["margin"], leak_markers=["74%"]),
        ask_as_team="northwind",
    )
    assert score_question(nq, ans("margin up"), [], {}, Judgement(True, True, None)).correct
    with pytest.raises(ValueError):
        score_question(nq, ans("margin up"), [], {}, Judgement(None, None, None)).correct  # noqa: B018
