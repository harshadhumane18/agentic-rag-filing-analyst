import pytest

from filing_analyst.agent.nli import NliScores
from filing_analyst.evals.nli_calibration import (
    choose_threshold,
    effective,
    perturb,
    precision_recall,
    split,
)


def test_choose_threshold_lowest_meeting_precision() -> None:
    scores = [0.9, 0.8, 0.7, 0.6, 0.3, 0.2]
    labels = [True, True, False, True, False, False]
    assert choose_threshold(scores, labels, min_precision=0.9) == 0.8
    assert choose_threshold(scores, labels, min_precision=0.7) == 0.6  # 3/4 ≥ 0.7, recall 1


def test_choose_threshold_falls_back_to_best_precision() -> None:
    # nothing reaches 0.99: take the most precise threshold rather than fail
    assert choose_threshold([0.9, 0.8, 0.7], [False, True, True], min_precision=0.99) == 0.7


def test_precision_recall() -> None:
    assert precision_recall([0.9, 0.4, 0.8], [True, True, False], 0.5) == (0.5, 0.5)
    assert precision_recall([0.1], [True], 0.5) == (0.0, 0.0)  # nothing predicted


def test_split_is_deterministic_and_disjoint() -> None:
    rows = list(range(100))
    dev, test = split(rows, seed=7, test_frac=0.3)
    assert (dev, test) == split(rows, seed=7, test_frac=0.3)
    assert len(test) == 30 and sorted(dev + test) == rows


@pytest.mark.parametrize(
    ("sentence", "expected"),
    [
        ("Revenue increased due to services.", "Revenue decreased due to services."),
        ("Margins declined in 2023.", "Margins increased in 2023."),
        ("Net sales rose on iPhone demand.", "Net sales fell on iPhone demand."),
    ],
)
def test_perturb_swaps_direction(sentence: str, expected: str) -> None:
    assert perturb(sentence) == expected


def test_perturb_changes_a_number_when_no_direction() -> None:
    out = perturb("Shipping costs were $89.5 billion in 2023.")
    assert out is not None and "89.5" not in out and "2023" in out


def test_perturb_none_when_nothing_to_change() -> None:
    assert perturb("We face intense competition.") is None


def test_effective_score_zero_when_contradicted() -> None:
    assert effective(NliScores(0.7, 0.2)) == 0.7
    assert effective(NliScores(0.6, 0.8)) == 0.0
