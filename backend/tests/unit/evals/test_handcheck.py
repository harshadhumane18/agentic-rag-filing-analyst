from filing_analyst.evals.golden import NumericExpected, Question
from filing_analyst.evals.handcheck import render_handcheck


def test_the_worksheet_leaves_the_verdicts_to_the_owner() -> None:
    q = Question(
        id="lookup-001",
        type="lookup",
        question="What was Apple's total revenue for fiscal 2024?",
        expected=NumericExpected(value=391035000000, unit="USD"),
    )
    md = render_handcheck(
        "r1",
        [(q, {"graded_value": "$391.0 billion", "numeric_correct": True}, "https://sec.gov/x")],
    )
    row = md.strip().splitlines()[-1]
    assert row.endswith("|  |  |")  # Owner verdict and Notes are blank
    assert "391035000000 USD" in row and "right" in row and "[filing](https://sec.gov/x)" in row
    assert "Nothing here has been checked by a person" in md
