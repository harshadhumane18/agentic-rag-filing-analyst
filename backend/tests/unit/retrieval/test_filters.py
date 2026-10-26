from pathlib import Path

import pytest

from filing_analyst.corpus.manifest import load_corpus
from filing_analyst.retrieval.filters import extract_filters
from filing_analyst.retrieval.rewrite import load_synonyms, rule_rewrite
from filing_analyst.retrieval.types import Filters

CONFIG = Path(__file__).resolve().parents[3] / "config"
COS = load_corpus(CONFIG / "corpus.yaml").companies
SYN = load_synonyms(CONFIG / "synonyms.yaml")


@pytest.mark.parametrize(
    ("text", "tickers"),
    [
        ("a C-suite memo about AI", set()),
        ("Citigroup's 2023 net interest income", {"C"}),
        ("C 2024 10-K risk factors", {"C"}),
        ("an MS in finance", set()),
        ("Morgan Stanley's FY2024 revenue", {"MS"}),
        ("Compare JPMorgan and Bank of America NII in FY2023", {"JPM", "BAC"}),
        ("How did the cost of goods sold change?", set()),
        ("Apple and AAPL", {"AAPL"}),
        ("Exxon capex", {"XOM"}),
        ("Home Depot vs Lowe's comparable sales", {"HD", "LOW"}),
    ],
)
def test_ticker_extraction(text: str, tickers: set[str]) -> None:
    assert set(extract_filters(text, COS).tickers) == tickers


def test_years_quarters_sections() -> None:
    f = extract_filters("Apple FY2023 risk factors and Q2 2024 MD&A", COS)
    assert f.fiscal_years == {2023, 2024} and f.fiscal_periods == {"Q2"}
    assert f.section_keys == {"1A", "II-1A", "7", "I-2"}
    assert extract_filters(
        "second quarter of fiscal 2024 legal proceedings", COS
    ).fiscal_periods == {"Q2"}
    assert extract_filters("full year results", COS).fiscal_periods == {"FY"}
    assert extract_filters("cybersecurity", COS).section_keys == {"1C"}


def test_multi_part_split_and_synonyms() -> None:
    f = extract_filters("Compare JPMorgan and Bank of America net interest income in FY2023", COS)
    qs = rule_rewrite("Compare JPMorgan and Bank of America net interest income in FY2023", f, SYN)
    by_ticker = {next(iter(q.filters.tickers)) for q in qs}
    assert by_ticker == {"JPM", "BAC"} and all(q.filters.fiscal_years == {2023} for q in qs)


def test_synonym_variants() -> None:
    qs = rule_rewrite(
        "What was Apple's revenue in 2024?", Filters(tickers=frozenset({"AAPL"})), SYN
    )
    texts = [q.text for q in qs]
    assert texts[0] == "What was Apple's revenue in 2024?"
    assert "What was Apple's net sales in 2024?" in texts and len(texts) == 3
    assert rule_rewrite("Describe the risks", Filters(), SYN)[0].text == "Describe the risks"
    assert len(rule_rewrite("Describe the risks", Filters(), SYN)) == 1


def test_deterministic() -> None:
    t = "Compare Chevron and Exxon capex in fiscal 2024"
    assert rule_rewrite(t, extract_filters(t, COS), SYN) == rule_rewrite(
        t, extract_filters(t, COS), SYN
    )
