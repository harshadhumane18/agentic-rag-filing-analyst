from decimal import Decimal
from pathlib import Path

import pytest
from pydantic import ValidationError

from filing_analyst.evals.golden import (
    AbstainExpected,
    FactLocator,
    NumericExpected,
    Question,
    golden_hash,
    load_golden,
    write_jsonl,
)


def q(i: int, **kw: object) -> Question:
    base: dict[str, object] = {
        "id": f"lookup-{i:03d}",
        "type": "lookup",
        "question": f"Question {i}?",
        "tickers": ["AAPL"],
        "fiscal_year": 2024,
        "fiscal_period": "FY",
        "expected": NumericExpected(value=Decimal("391035000000"), unit="USD"),
        "evidence": [
            FactLocator(cik="0000320193", concept="Revenues", fiscal_year=2024, fiscal_period="FY")
        ],
    }
    base.update(kw)
    return Question.model_validate(base)


def test_round_trip(tmp_path: Path) -> None:
    write_jsonl(tmp_path / "v1" / "lookup.jsonl", [q(2), q(1)])
    loaded = load_golden("v1", root=tmp_path)
    assert [x.id for x in loaded] == ["lookup-001", "lookup-002"]
    assert loaded[0].expected == NumericExpected(value=Decimal("391035000000"), unit="USD")


def test_duplicate_ids_rejected(tmp_path: Path) -> None:
    write_jsonl(tmp_path / "v1" / "a.jsonl", [q(1)])
    write_jsonl(tmp_path / "v1" / "b.jsonl", [q(1)])
    with pytest.raises(ValueError, match="duplicate"):
        load_golden("v1", root=tmp_path)


def test_team_note_requires_team() -> None:
    with pytest.raises(ValidationError):
        q(1, id="team_note-001", type="team_note", expected=AbstainExpected(reason="not_in_corpus"))


def test_hash_stable_and_sensitive(tmp_path: Path) -> None:
    write_jsonl(tmp_path / "v1" / "lookup.jsonl", [q(1)])
    h1 = golden_hash("v1", root=tmp_path)
    assert h1 == golden_hash("v1", root=tmp_path)
    write_jsonl(tmp_path / "v1" / "lookup.jsonl", [q(1, question="Changed?")])
    assert golden_hash("v1", root=tmp_path) != h1
