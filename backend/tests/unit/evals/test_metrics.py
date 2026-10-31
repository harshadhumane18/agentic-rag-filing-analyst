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
        final_claim=0 if cites else None,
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


# --- metric honesty (roadmap M9 9.7) ---------------------------------------------------------

NO_JUDGE = Judgement(None, None, None)
REV = NumericExpected(value=Decimal(391035000000), unit="USD")


def claims_answer(*texts: str, final: int | None, leader: str | None = None) -> Answer:
    return Answer(
        answer_markdown=" ".join(texts),
        confidence=0.5,
        abstained=False,
        claims=[Claim(text=t, kind="numeric", citations=[ref(A)]) for t in texts],
        final_claim=final,
        leader=leader,
    )


def test_numeric_graded_on_final_claim_only() -> None:
    qq = q("lookup-001", "lookup", REV)
    hedged = claims_answer("Revenue was $391.0 billion.", "Net income was $93.7 billion.", final=1)
    s = score_question(qq, hedged, [], {}, NO_JUDGE)
    assert s.numeric_correct is False and s.graded_value == "Net income was $93.7 billion."
    good = claims_answer("Revenue was $391.0 billion.", final=0)
    assert score_question(qq, good, [], {}, NO_JUDGE).correct


def test_no_final_claim_is_incorrect() -> None:
    qq = q("lookup-001", "lookup", REV)
    s = score_question(
        qq, claims_answer("Revenue was $391.0 billion.", final=None), [], {}, NO_JUDGE
    )
    assert s.correct is False and s.graded_value is None


def test_comparison_wrong_leader_incorrect() -> None:
    qq = q(
        "comparison-001",
        "comparison",
        NumericExpected(value=Decimal(330113000000), unit="USD"),
        meta={"higher": "AAPL"},
        tickers=["AAPL", "NVDA"],
    )
    names = {"AAPL": "Apple Inc.", "NVDA": "NVIDIA CORP"}
    text = "The difference was $330.1 billion."
    right = claims_answer(text, final=0, leader="Apple")
    wrong = claims_answer(text, final=0, leader="NVIDIA")
    assert score_question(qq, right, [], {}, NO_JUDGE, names=names).correct
    assert not score_question(qq, wrong, [], {}, NO_JUDGE, names=names).correct
    assert not score_question(
        qq, claims_answer(text, final=0), [], {}, NO_JUDGE, names=names
    ).correct


def test_leader_matches_ticker_or_name() -> None:
    from filing_analyst.evals.metrics import leader_matches

    assert leader_matches("AAPL", "AAPL", "Apple Inc.")
    assert leader_matches("Apple Inc", "AAPL", "Apple Inc.")
    assert leader_matches("apple", "AAPL", "Apple Inc.")
    assert not leader_matches("Microsoft", "AAPL", "Apple Inc.")
    assert not leader_matches(None, "AAPL", "Apple Inc.")


def test_errors_count_as_wrong() -> None:
    qs = [q("lookup-001", "lookup", REV), q("lookup-002", "lookup", REV)]
    good = score_question(
        qs[0], claims_answer("Revenue was $391.0 billion.", final=0), [], {}, NO_JUDGE
    )
    summary = aggregate({"lookup-001": good}, qs, errors=["lookup-002"])
    assert summary.overall["correct"].value == 0.5 and summary.overall["correct"].n == 2
    assert summary.overall["numeric_accuracy"].n == 2


def test_coverage_and_accuracy_when_answered() -> None:
    qs = [
        q("lookup-001", "lookup", REV),
        q("lookup-002", "lookup", REV),
        q("lookup-003", "lookup", REV),
        q("unanswerable-001", "unanswerable", AbstainExpected(reason="advice")),
    ]
    right = claims_answer("Revenue was $391.0 billion.", final=0)
    wrong = claims_answer("Revenue was $1.0 billion.", final=0)
    scores = {
        "lookup-001": score_question(qs[0], right, [], {}, NO_JUDGE),
        "lookup-002": score_question(qs[1], wrong, [], {}, NO_JUDGE),
        "lookup-003": score_question(qs[2], ans("n/a", abstained=True), [], {}, NO_JUDGE),
        "unanswerable-001": score_question(qs[3], ans("n/a", abstained=True), [], {}, NO_JUDGE),
    }
    o = aggregate(scores, qs).overall
    assert round(o["coverage"].value, 2) == 0.67 and o["coverage"].n == 3
    assert o["accuracy_when_answered"].value == 0.5 and o["accuracy_when_answered"].n == 2


def test_errors_do_not_count_as_refusals() -> None:
    qs = [
        q(f"unanswerable-00{i}", "unanswerable", AbstainExpected(reason="advice")) for i in (1, 2)
    ]
    refused = score_question(qs[0], ans("n/a", abstained=True), [], {}, NO_JUDGE)
    o = aggregate({"unanswerable-001": refused}, qs, errors=["unanswerable-002"]).overall
    assert o["abstention_recall"].value == 0.5 and o["abstention_recall"].n == 2
    assert o["abstention_precision"].n == 1  # a crash is not an abstention
    assert o["correct"].value == 0.5


def test_errors_are_unanswered_not_wrong_answers() -> None:
    qs = [q("lookup-001", "lookup", REV), q("lookup-002", "lookup", REV)]
    good = score_question(
        qs[0], claims_answer("Revenue was $391.0 billion.", final=0), [], {}, NO_JUDGE
    )
    o = aggregate({"lookup-001": good}, qs, errors=["lookup-002"]).overall
    assert o["coverage"].value == 0.5 and o["accuracy_when_answered"].n == 1


def test_one_sided_gold_is_unscorable_not_a_hit() -> None:
    groups = {"apple": {A}, "nvidia": set()}  # NVIDIA's evidence couldn't be located
    assert hit_at_k([A], groups, 5) is None
    qq = q("comparison-001", "comparison", REV)
    s = score_question(qq, ans("n/a", abstained=True), [A], groups, NO_JUDGE)
    assert s.hit_at_10 is None and s.gold_incomplete


def test_leader_name_variants() -> None:
    from filing_analyst.evals.metrics import leader_matches

    assert leader_matches("ExxonMobil", "XOM", "EXXON MOBIL CORP")
    assert leader_matches("Schlumberger", "SLB", "SCHLUMBERGER LIMITED/NV")
    assert leader_matches("The Home Depot", "HD", "HOME DEPOT, INC.")
    assert leader_matches("J.P. Morgan", "JPM", "JPMORGAN CHASE & CO")
    assert leader_matches("Google", "GOOGL", "Alphabet Inc.")
    assert not leader_matches("Chevron", "XOM", "EXXON MOBIL CORP")
    assert not leader_matches("Ex", "XOM", "EXXON MOBIL CORP")  # too short to mean anything
