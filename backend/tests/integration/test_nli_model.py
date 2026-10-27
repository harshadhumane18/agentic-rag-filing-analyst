import time
from pathlib import Path

import pytest

from filing_analyst.agent.nli import OnnxNli

pytestmark = pytest.mark.model

PREMISE = "Services net sales increased due to higher advertising, cloud and App Store revenue."


def test_entailment_orders_supported_above_unsupported() -> None:
    nli = OnnxNli(cache_dir=Path.home() / ".cache" / "filing-analyst-nli")
    supported = nli.entailment(PREMISE, "Services revenue grew because of App Store revenue.")
    contradicted = nli.entailment(PREMISE, "Services revenue declined.")
    print(f"\nrepo={nli.repo} supported={supported:.3f} contradicted={contradicted:.3f}")
    assert supported > 0.5 and contradicted < 0.2
    t0 = time.perf_counter()
    for _ in range(20):
        nli.entailment(PREMISE, "Services revenue grew because of App Store revenue.")
    print(f"20 pairs in {(time.perf_counter() - t0) * 1000:.0f} ms")
