"""Agent trajectory metrics (M12 12.5): the path the agent took, not only where it ended."""

from typing import Any

from filing_analyst.evals.golden import AbstainExpected, NumericExpected, Question, TextExpected
from filing_analyst.evals.trajectory import render_trajectories, summarise_trajectories, trajectory


def q(qtype: str, expected: Any) -> Question:
    return Question.model_validate(
        {"id": f"{qtype}-001", "type": qtype, "question": "What was it?", "expected": expected}
    )


def calls(*names: tuple[str, dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {"id": f"c{i}", "name": n, "arguments": a} for i, (n, a) in enumerate(names)
            ],
        },
        {"role": "tool", "content": "ok"},
    ]


LOOKUP = q("lookup", NumericExpected(value=1, unit="USD"))


def test_a_direct_lookup() -> None:
    t = trajectory(
        calls(("get_financial_fact", {"ticker": "AAPL"})), [("reasoning", "groq", "m")], LOOKUP
    )
    assert t["tools"] == ["get_financial_fact"] and t["right_first_tool"] is True
    assert (t["steps"], t["min_steps"], t["redundant"], t["model_switches"]) == (1, 1, 0, 0)


def test_repeats_and_switches_are_counted() -> None:
    narrative = q("narrative", TextExpected(reference_answer="r", key_points=["k"]))
    msgs = calls(("search_documents", {"query": "x"}), ("search_documents", {"query": "x"}))
    used = [("reasoning", "groq", "a"), ("reasoning", "gemini", "b"), ("fast", "groq", "c")]
    t = trajectory(msgs, used, narrative)
    assert t["redundant"] == 1 and t["model_switches"] == 1  # the fast role's model is its own


def test_unanswerable_with_no_tools_has_no_expected_tool() -> None:
    t = trajectory([], [], q("unanswerable", AbstainExpected(reason="advice")))
    assert t["right_first_tool"] is None and t["steps"] == 0


def test_summary_by_type() -> None:
    good = trajectory(calls(("get_financial_fact", {})), [], LOOKUP)
    bad = trajectory(calls(("search_documents", {}), ("get_financial_fact", {})), [], LOOKUP)
    rows = [
        {"question_id": "lookup-001", "trajectory": good, "tokens": 100, "latency_ms": 1000},
        {"question_id": "lookup-002", "trajectory": bad, "tokens": 300, "latency_ms": 3000},
        {"question_id": "lookup-003", "trajectory": None, "tokens": 5, "latency_ms": 5},
    ]
    s = summarise_trajectories(rows)["lookup"]
    assert s["n"] == 2 and s["right_first_tool"] == 0.5 and s["steps_over_min"] == 0.5
    assert s["tokens_p50"] == 200 and s["latency_p50_ms"] == 2000
    assert "| lookup | 2 | 50% |" in render_trajectories(summarise_trajectories(rows))
