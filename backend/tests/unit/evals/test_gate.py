from filing_analyst.evals.gate import gate_failures


def est(value: float, n: int = 20) -> dict[str, float]:
    return {"value": value, "lo": 0.0, "hi": 1.0, "n": n}


BASE = {"overall": {"correct": est(0.80), "mrr": est(0.50), "leak_rate": est(0.0, 3)}}


def test_drop_within_one_question_passes() -> None:
    cur = {"overall": {"correct": est(0.75), "mrr": est(0.46), "leak_rate": est(0.0, 3)}}
    assert gate_failures(BASE, cur) == []


def test_drop_beyond_one_question_fails() -> None:
    cur = {"overall": {"correct": est(0.70), "mrr": est(0.50), "leak_rate": est(0.0, 3)}}
    (msg,) = gate_failures(BASE, cur)
    assert msg.startswith("correct")


def test_any_leak_missing_metric_or_error_fails() -> None:
    cur = {"overall": {"correct": est(0.80), "leak_rate": est(1 / 3, 3)}, "errors": ["q-1"]}
    fails = gate_failures(BASE, cur)
    assert [f.split(":")[0] for f in fails] == ["mrr", "leak_rate", "errors"]


def test_a_prompt_change_asks_for_a_re_record() -> None:
    cur = {"overall": BASE["overall"], "prompt": "bbbbbbbbbbbb"}
    (msg,) = gate_failures({**BASE, "prompt": "aaaaaaaaaaaa"}, cur)
    assert msg.startswith("prompts changed") and "re-record" in msg
    assert gate_failures(BASE, cur) == []  # an older baseline without a version: no check


FLOORS = {"overall": {"correct": 0.70}, "by_type": {"narrative": {"correct": 0.6}}}


def test_absolute_and_per_type_floors() -> None:
    from filing_analyst.evals.gate import gate_failures

    cur = {
        "overall": {"correct": est(0.80), "mrr": est(0.50), "leak_rate": est(0.0, 3)},
        "by_type": {"narrative": {"correct": est(0.5, 4)}},
    }
    assert gate_failures(BASE, cur) == []  # no floors: as before
    (msg,) = gate_failures(BASE, cur, FLOORS)
    assert msg == "narrative correct: 0.50 < floor 0.60"
    low = {**cur, "overall": {**cur["overall"], "correct": est(0.65)}}
    assert "correct: 0.65 < floor 0.70" in gate_failures({"overall": {}}, low, FLOORS)


def rows(hits: list[bool]) -> dict[str, dict[str, float]]:
    return {f"q{i}": {"hit_at_10": 1.0 if h else 0.0} for i, h in enumerate(hits)}


def test_the_paired_retrieval_gate_catches_a_seeded_regression() -> None:
    from filing_analyst.evals.gate import paired_gate

    base = [i % 5 < 3 for i in range(100)]  # 60 hits
    worse = [h and i % 10 >= 3 for i, h in enumerate(base)]  # 30% of the hits lost
    assert paired_gate(rows(base), rows(base)) == []
    (msg,) = paired_gate(rows(base), rows(worse))
    assert msg.startswith("hit_at_10: significantly worse")
    better = [True] * 100
    assert paired_gate(rows(base), rows(better)) == []
