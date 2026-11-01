import time
from pathlib import Path

import pytest

from filing_analyst.agent.nli import OnnxNli

pytestmark = pytest.mark.model

PREMISE = "Services net sales increased due to higher advertising, cloud and App Store revenue."


def test_entailment_orders_supported_above_unsupported() -> None:
    nli = OnnxNli(cache_dir=Path.home() / ".cache" / "filing-analyst-nli")
    good = "Services revenue grew because of App Store revenue."
    supported, contradicted = nli.scores([(PREMISE, good), (PREMISE, "Services revenue declined.")])
    print(f"\nrepo={nli.repo} supported={supported} contradicted={contradicted}")
    assert supported.entailment > 0.5 and contradicted.entailment < 0.2
    assert contradicted.contradiction > contradicted.entailment
    t0 = time.perf_counter()
    nli.scores([(PREMISE, good)] * 20)
    print(f"20 pairs (one batch) in {(time.perf_counter() - t0) * 1000:.0f} ms")


def test_batched_scores_match_single_scores_despite_padding() -> None:
    nli = OnnxNli(cache_dir=Path.home() / ".cache" / "filing-analyst-nli")
    short = (PREMISE, "Services grew.")
    long = (PREMISE * 6, "Services revenue grew because of App Store revenue.")
    (alone,) = nli.scores([short])
    batched, _ = nli.scores([short, long])
    # the int8 model quantizes activations per batch, so neighbours shift scores slightly;
    # a padding/attention-mask bug would move them far more
    assert abs(alone.entailment - batched.entailment) < 0.01
