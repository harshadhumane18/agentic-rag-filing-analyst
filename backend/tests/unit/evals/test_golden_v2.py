"""Golden v2 (M12 12.1): ~150 templated questions per numeric type, analyst phrasing, a frozen
30/70 dev/test split, and future questions relative to the latest filing."""

from collections import Counter

from filing_analyst.evals.gen_v2 import future_questions, generate_numeric_v2
from filing_analyst.evals.golden import Question, assign_split
from filing_analyst.evals.metrics import wilson
from tests.unit.evals.test_gen_numeric import CORPUS, FakeFacts


def test_the_split_is_about_thirty_percent_dev_and_frozen() -> None:
    ids = [f"lookup-{i:03d}" for i in range(1, 501)]
    dev = sum(assign_split(i) == "dev" for i in ids)
    assert 125 <= dev <= 175
    assert [assign_split(i) for i in ids[:20]] == [assign_split(i) for i in ids[:20]]


async def test_v2_numeric_size_phrasing_and_power() -> None:
    qs = await generate_numeric_v2(FakeFacts(), CORPUS)
    counts = Counter(q.type for q in qs)
    assert all(140 <= counts[t] <= 160 for t in ("lookup", "calculation", "comparison")), counts
    assert len({q.id for q in qs}) == len(qs)
    for q in qs:
        assert q.split in ("dev", "test")
        assert not any(s in q.question for s in (" INC", " CORP", "/NEW", "/DE/", " Inc.")), (
            q.question
        )
    for t in ("lookup", "calculation", "comparison"):
        n = sum(q.type == t and q.split == "test" for q in qs)
        lo, hi = wilson(n // 2, n)
        assert n >= 96 and (hi - lo) / 2 <= 0.10, (t, n)
    phrasings = {q.question.split(" ")[0] for q in qs if q.type == "lookup"}
    assert len(phrasings) >= 2  # more than one way of asking


def test_future_questions_ask_past_the_latest_filing() -> None:
    qs = future_questions(CORPUS, {"AAPL": 2024, "NVDA": 2025, "JPM": 2024}, this_year=2024)
    years = {q.tickers[0]: q.fiscal_year for q in qs}
    assert years["NVDA"] == 2026 and years["AAPL"] == 2025
    later = future_questions(CORPUS, {"AAPL": 2024}, this_year=2026)
    assert later[0].fiscal_year == 2027  # the corpus lags the calendar: still truly future
    assert all(isinstance(q, Question) and q.expected.reason == "future_period" for q in qs)  # type: ignore[union-attr]


def test_the_committed_v2_set_uses_analyst_names() -> None:
    import re

    from filing_analyst.evals.golden import load_golden

    qs = load_golden("v2")
    suffix = re.compile(r"\b(Inc|Corp|Corporation|LLC)\b\.?|/NEW|/DE/|Platforms, Inc")
    bad = [q.question for q in qs if suffix.search(q.question)]
    assert bad == []
    assert all(q.split in ("dev", "test") for q in qs)
