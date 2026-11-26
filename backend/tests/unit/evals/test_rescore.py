"""Re-scoring stored answers with the current grader, without any LLM (owner, 2026-11-25)."""

from typing import Any

import pytest

from filing_analyst.evals.golden import load_golden
from filing_analyst.evals.rescore import check_rescorable, rescored

QS = {q.id: q for q in load_golden("v2", split="dev")}
EPS = QS["lookup-149"]  # ConocoPhillips diluted EPS, FY2023: 9.06


def scores(**kw: Any) -> dict[str, Any]:
    return {
        "correct": False,
        "numeric_correct": False,
        "abstained": False,
        "graded_value": "ConocoPhillips reported diluted earnings per share of $9.06 for 2023.",
        "faithful": True,
        **kw,
    }


def test_a_numeric_grade_is_recomputed_and_nothing_else() -> None:
    new = rescored(EPS, scores(), {"leader": None}, {})
    assert new == scores(correct=True, numeric_correct=True)


def test_unchanged_abstained_errored_and_judged_rows_are_left_alone() -> None:
    assert rescored(EPS, scores(graded_value="EPS was $1.00 per share."), {}, {}) is None
    assert rescored(EPS, scores(abstained=True, graded_value=None), {}, {}) is None
    narrative = next(q for q in QS.values() if q.type == "narrative")
    assert rescored(narrative, scores(numeric_correct=None), {}, {}) is None


def test_a_comparison_still_needs_the_right_leader() -> None:
    q = next(q for q in QS.values() if q.type == "comparison" and q.meta.get("higher"))
    text = f"The gap was ${q.expected.value}."  # type: ignore[union-attr]
    row = scores(graded_value=text)
    names = {q.meta["higher"]: "Right Co"}
    assert rescored(q, row, {"leader": "Right Co"}, names) == row | {
        "correct": True,
        "numeric_correct": True,
    }
    assert rescored(q, row, {"leader": "Wrong Co"}, names) is None


@pytest.mark.parametrize(
    ("golden_hash", "status", "summary"),
    [
        ("abc:test", "done", {}),
        ("abc:test:exclude=team_note", "done", {}),
        ("abc", "done", {}),  # no split: v1, left as published
        ("abc:dev", "aborted", {"void": True}),
        ("abc:dev", "running", None),
    ],
)
def test_only_finished_dev_runs_can_be_rescored(
    golden_hash: str, status: str, summary: dict[str, Any] | None
) -> None:
    with pytest.raises(ValueError):
        check_rescorable(golden_hash, status, summary)
    check_rescorable("abc:dev:exclude=team_note", "done", {"overall": {}})
