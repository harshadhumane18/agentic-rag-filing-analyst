"""The owner's hand-check worksheet (M12 12.2). Code samples and lays it out; only a person
fills in the verdicts, by reading the filing's printed statements."""

from typing import Any

from filing_analyst.evals.golden import Question

VERDICTS = "`right` / `wrong` / `gold wrong`"


def render_handcheck(run_id: str, rows: list[tuple[Question, dict[str, Any], str | None]]) -> str:
    lines = [
        f"# Hand check: {len(rows)} numeric answers of run `{run_id}`",
        "",
        "For the owner. Open each filing, find the figure in its printed statements, and fill in "
        f"**Owner verdict** ({VERDICTS}) and **Notes**. Nothing here has been checked by a "
        "person until those columns are filled in.",
        "",
        "| # | Question | Gold | System answer | System graded | Filing | Owner verdict | Notes |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for i, (q, sc, url) in enumerate(rows, start=1):
        exp = q.expected
        gold = f"{getattr(exp, 'value', '')} {getattr(exp, 'unit', '')}".strip()
        said = sc.get("graded_value") or ("(abstained)" if sc.get("abstained") else "—")
        nc = sc.get("numeric_correct")
        graded = "—" if nc is None else ("right" if nc else "wrong")
        link = f"[filing]({url})" if url else "—"
        question = q.question.replace("|", "/")
        lines.append(f"| {i} | `{q.id}` {question} | {gold} | {said} | {graded} | {link} |  |  |")
    return "\n".join(lines) + "\n"
