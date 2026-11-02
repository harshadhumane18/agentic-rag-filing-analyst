"""Paired statistics (M12 12.4): comparisons are made per question, not by overlapping CIs."""

import pytest

from filing_analyst.evals.stats import compare_rows, mcnemar, min_detectable_delta, paired_bootstrap


def test_mcnemar_exact_on_the_discordant_pairs() -> None:
    a = [False] * 10 + [True] * 2 + [True] * 30
    b = [True] * 10 + [False] * 2 + [True] * 30
    m = mcnemar(a, b)
    assert (m.b_only, m.a_only) == (10, 2)
    assert m.p == pytest.approx(0.0386, abs=1e-3)


def test_all_tied_rows_are_no_difference() -> None:
    same = [1.0, 0.0, 1.0, 1.0]
    assert mcnemar([x == 1 for x in same], [x == 1 for x in same]).p == 1.0
    r = paired_bootstrap(same, same)
    assert (r.delta, r.lo, r.hi, r.p) == (0.0, 0.0, 0.0, 1.0)


def test_the_bootstrap_is_deterministic_and_covers_the_truth() -> None:
    a = [0.0] * 50 + [1.0] * 50
    b = [1.0] * 100
    r1, r2 = paired_bootstrap(a, b, seed=3), paired_bootstrap(a, b, seed=3)
    assert r1 == r2
    assert r1.delta == pytest.approx(0.5) and r1.lo <= 0.5 <= r1.hi and r1.lo > 0
    assert r1.p < 0.01


def test_minimum_detectable_delta_at_the_v1_size() -> None:
    assert 0.10 < min_detectable_delta(143, 0.36) < 0.20
    assert min_detectable_delta(600, 0.36) < min_detectable_delta(143, 0.36)


def test_compare_uses_the_shared_scored_questions() -> None:
    a = {
        "q1": {"correct": True},
        "q2": {"correct": False},
        "q3": {"correct": None},
        "q4": {"correct": True},
    }
    b = {
        "q1": {"correct": True},
        "q2": {"correct": True},
        "q3": {"correct": True},
        "q5": {"correct": False},
    }
    c = compare_rows(a, b, "correct")
    assert c is not None
    assert c.n == 2  # q1, q2: q3 is unscored in A, q4/q5 aren't in both
    assert (c.a_value, c.b_value, c.delta) == (0.5, 1.0, 0.5)
    assert c.mde is not None
    assert compare_rows(a, b, "missing_metric") is None
