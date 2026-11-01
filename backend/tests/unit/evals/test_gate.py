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
