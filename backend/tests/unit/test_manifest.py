from pathlib import Path

import pytest
from pydantic import ValidationError

from filing_analyst.config import Settings
from filing_analyst.corpus.manifest import load_concepts, load_corpus

BACKEND = Path(__file__).resolve().parents[2]

ROW = "{ticker: %s, cik: '%s', name: %s, sector: %s, fiscal_year_end: '1231'}"


def write(tmp_path: Path, rows: list[str]) -> Path:
    p = tmp_path / "corpus.yaml"
    p.write_text("companies:\n" + "".join(f"  - {r}\n" for r in rows))
    return p


def test_corpus_loads_with_scope(tmp_path: Path) -> None:
    c = load_corpus(write(tmp_path, [ROW % ("AAPL", "0000320193", "Apple", "big_tech")]))
    assert c.companies[0].cik == "0000320193" and c.companies[0].fiscal_year_end == "1231"
    assert c.forms == frozenset({"10-K", "10-Q", "10-K/A", "10-Q/A"})
    assert list(c.fiscal_years) == [2022, 2023, 2024]
    assert c.by_ticker("aapl").name == "Apple"


@pytest.mark.parametrize(
    "rows",
    [
        [ROW % ("AAPL", "0000320193", "A", "big_tech"), ROW % ("AAPL", "0000000001", "B", "banks")],
        [ROW % ("AAPL", "0000320193", "A", "crypto")],
        [ROW % ("AAPL", "320193", "A", "big_tech")],
    ],
)
def test_corpus_rejects_bad_rows(tmp_path: Path, rows: list[str]) -> None:
    with pytest.raises(ValueError):
        load_corpus(write(tmp_path, rows))


def test_concepts_load_and_every_metric_nonempty() -> None:
    concepts = load_concepts(BACKEND / "config" / "concepts.yaml")
    assert concepts["revenue"][0] == "RevenueFromContractWithCustomerExcludingAssessedTax"
    assert all(concepts.values()) and "net_interest_income" in concepts


def test_sec_user_agent_requires_email_shape(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FA_DB_APP_URL", "postgresql+psycopg://fa_app:x@h/db")
    monkeypatch.setenv("SEC_USER_AGENT", "no email here")
    with pytest.raises(ValidationError):
        Settings(_env_file=None)  # type: ignore[call-arg]
    monkeypatch.setenv("SEC_USER_AGENT", "Jane Doe jane@example.com")
    assert Settings(_env_file=None).sec_user_agent == "Jane Doe jane@example.com"  # type: ignore[call-arg]


def test_rate_limit_ceiling(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FA_DB_APP_URL", "postgresql+psycopg://fa_app:x@h/db")
    monkeypatch.setenv("FA_SEC_RATE_LIMIT_PER_S", "11")
    with pytest.raises(ValidationError):
        Settings(_env_file=None)  # type: ignore[call-arg]


def test_shipped_corpus_has_32_companies_8_per_sector() -> None:
    from collections import Counter

    corpus = load_corpus(BACKEND / "config" / "corpus.yaml")
    assert len(corpus.companies) == 32
    assert Counter(c.sector for c in corpus.companies) == {
        "big_tech": 8,
        "banks": 8,
        "retail": 8,
        "energy": 8,
    }
    assert corpus.by_ticker("WMT").fiscal_year_end == "0131"
