"""Analyst phrasing for company names (M12 12.1): no SEC-registrant suffixes in questions."""

import pytest

from filing_analyst.evals.names import analyst_name


@pytest.mark.parametrize(
    ("sec", "ticker", "want"),
    [
        ("COSTCO WHOLESALE CORP /NEW", "COST", "Costco"),
        ("Apple Inc.", "AAPL", "Apple"),
        ("JPMORGAN CHASE & CO", "JPM", "JPMorgan Chase"),
        ("US BANCORP \\DE\\", "USB", "U.S. Bancorp"),
        ("LOWES COMPANIES INC", "LOW", "Lowe's"),
        ("EXXON MOBIL CORP", "XOM", "ExxonMobil"),
        ("ACME WIDGETS CORP /DE/", "ACME", "Acme Widgets"),  # not in the table: cleaned
        ("Foo Holdings, Inc.", "FOO", "Foo Holdings"),
    ],
)
def test_analyst_names(sec: str, ticker: str, want: str) -> None:
    assert analyst_name(sec, ticker) == want


def test_every_corpus_company_has_a_clean_name() -> None:
    from pathlib import Path

    from filing_analyst.corpus.manifest import load_corpus

    corpus = load_corpus(Path(__file__).parents[3] / "config" / "corpus.yaml")
    for c in corpus.companies:
        name = analyst_name(c.name, c.ticker)
        assert not any(s in f" {name} " for s in (" INC", " CORP", "/", "\\", " Inc", " Corp")), (
            name
        )
