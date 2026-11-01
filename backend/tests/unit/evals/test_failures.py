from filing_analyst.evals.failures import analyse, classify, render
from filing_analyst.evals.golden import load_golden

QS = load_golden("v1")
LOOKUP = next(q for q in QS if q.type == "lookup")
UNANSWERABLE = next(q for q in QS if q.type == "unanswerable")
NARRATIVE = next(q for q in QS if q.type == "narrative")


def test_each_result_gets_one_mode() -> None:
    assert classify(LOOKUP, {"correct": True}, None) is None
    abst = {"correct": False, "abstained": True}
    assert (
        classify(LOOKUP, abst, {"abstain_reason": "insufficient verified evidence"})
        == "verification"
    )
    assert classify(LOOKUP, abst, {"abstain_reason": "insufficient evidence"}) == "no_evidence"
    assert classify(LOOKUP, abst, {"abstain_reason": "out_of_scope"}) == "guard"
    assert (
        classify(LOOKUP, abst, {"abstain_reason": "The evidence lacks it."}) == "model_insufficient"
    )
    assert classify(LOOKUP, {"correct": False, "abstained": False}, {}) == "wrong_figure"
    assert classify(NARRATIVE, {"correct": False, "abstained": False}, {}) == "judged_wrong"
    assert (
        classify(UNANSWERABLE, {"correct": False, "abstained": False}, {})
        == "answered_unanswerable"
    )


def test_report_counts_modes_and_retrieval_attribution() -> None:
    rows = [
        {
            "question_id": LOOKUP.id,
            "scores": {"correct": False, "abstained": True, "hit_at_10": 1.0},
            "output": {"answer": {"abstain_reason": "insufficient verified evidence"}},
        },
        {
            "question_id": NARRATIVE.id,
            "scores": {"correct": False, "abstained": False, "hit_at_10": 0.0},
            "output": {"answer": {"answer_markdown": "x"}},
        },
        {"question_id": UNANSWERABLE.id, "scores": {"correct": True}, "output": {}},
    ]
    fs = analyse(QS, rows)
    assert [f.mode for f in fs] == ["verification", "judged_wrong"]
    md = render(fs, 3, {"id": "r", "pipeline": "agent", "tier": "full", "models": "m"})
    assert "**2 of 3 questions failed.**" in md and "| 1/1 |" in md and "| 0/1 |" in md


def test_m9_outcomes_have_their_own_modes() -> None:
    abst = {"correct": False, "abstained": True}
    answered = {"correct": False, "abstained": False}
    assert classify(LOOKUP, abst, {"abstain_reason": "invalid_output"}) == "unparseable"
    assert classify(LOOKUP, abst, {"abstain_reason": "truncated_output"}) == "unparseable"
    assert classify(LOOKUP, answered, {"partial": True}) == "partial"
    assert classify(LOOKUP, answered, {"final_claim": None, "claims": [{}]}) == "no_final_value"
