"""A filing-passage input must be a number that is in the passage, not digits that happen to be
(roadmap M9 9.2: '1,035,383' used to pass against '391,035 and 383,285')."""

from decimal import Decimal
from uuid import uuid4

import pytest

from filing_analyst.agent.calc_expr import CalcError
from filing_analyst.agent.state import Evidence
from filing_analyst.agent.tools.calculate import CalcInput, _resolve
from filing_analyst.answers.schema import ChunkRef


def passage(text: str) -> dict[str, Evidence]:
    ref = ChunkRef(
        chunk_id=uuid4(),
        document_id=uuid4(),
        char_start=0,
        char_end=len(text),
        source_kind="filing",
    )
    return {"E1": Evidence("E1", ref, text, "filing")}


def resolve(value: str, text: str) -> Decimal:
    return _resolve("x", CalcInput(evidence_id="E1", value=value), passage(text))


def test_concatenated_digits_refused() -> None:
    with pytest.raises(CalcError) as e:
        resolve("1,035,383", "Net sales were 391,035 and 383,285.")
    assert e.value.code == "forbidden"


def test_number_in_passage_accepted() -> None:
    assert resolve("391,035", "Net sales were 391,035 and 383,285.") == Decimal(391035)


def test_parenthesised_loss_is_negative() -> None:
    assert resolve("(1,234)", "Net loss (1,234) for the year.") == Decimal(-1234)


def test_prefix_of_a_number_refused() -> None:
    with pytest.raises(CalcError):
        resolve("391", "Net sales were 391,035.")


def test_two_numbers_refused() -> None:
    with pytest.raises(CalcError):
        resolve("12 and 13", "Items 12 and 13.")


def test_value_as_written_before_its_scale_word() -> None:
    # "391.0" is literally in "$391.0 billion"; the calculator works in figures as written
    assert resolve("391.0", "Total net sales were $391.0 billion.") == Decimal("391.0")
