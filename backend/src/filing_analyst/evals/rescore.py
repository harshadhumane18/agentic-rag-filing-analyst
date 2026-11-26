"""Re-score stored numeric answers with the current grader. No LLM, no new answers: only
`numeric_correct` and `correct` of numeric questions can change (owner, 2026-11-25). Finished dev
runs only: the test split is graded once, and void runs stay as they are."""

from typing import Any

from filing_analyst.answers.numbers import numeric_match
from filing_analyst.evals.golden import NumericExpected, Question
from filing_analyst.evals.metrics import leader_matches


def check_rescorable(golden_hash: str, status: str, summary: dict[str, Any] | None) -> None:
    """Raises ValueError unless the run is a finished, valid run on the dev split."""
    if "dev" not in golden_hash.split(":")[1:2]:
        raise ValueError("only dev-split runs can be re-scored")
    if status != "done" or summary is None or summary.get("void"):
        raise ValueError("only finished runs that are not void can be re-scored")


def rescored(
    q: Question,
    scores: dict[str, Any],
    answer: dict[str, Any] | None,
    names: dict[str, str],
) -> dict[str, Any] | None:
    """The row's scores under the current grader, or None when nothing changes."""
    text = scores.get("graded_value")
    if not isinstance(q.expected, NumericExpected) or scores.get("abstained") or not text:
        return None
    ok = numeric_match(q.expected, text)
    higher = q.meta.get("higher")
    if ok and higher:
        ok = leader_matches((answer or {}).get("leader"), higher, names.get(higher, higher))
    if ok == scores.get("numeric_correct"):
        return None
    return scores | {"numeric_correct": ok, "correct": ok}
