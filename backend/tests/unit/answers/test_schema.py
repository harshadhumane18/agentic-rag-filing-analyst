from decimal import Decimal
from uuid import uuid4

from filing_analyst.answers.schema import Answer, ChunkRef, Claim, FactRefModel


def test_answer_round_trip_with_mixed_evidence() -> None:
    a = Answer(
        answer_markdown="Revenue was $391.0B.",
        confidence=0.8,
        abstained=False,
        abstain_reason=None,
        as_of="latest",
        claims=[
            Claim(
                text="Revenue was $391.0B",
                kind="numeric",
                citations=[
                    ChunkRef(
                        chunk_id=uuid4(),
                        document_id=uuid4(),
                        char_start=0,
                        char_end=10,
                        source_kind="filing",
                    ),
                    FactRefModel(
                        fact_id=uuid4(),
                        concept="Revenues",
                        company_cik="0000320193",
                        period_end="2024-09-28",
                        value=Decimal(391035000000),
                        unit="USD",
                        filing_accession="a",
                    ),
                ],
            )
        ],
    )
    back = Answer.model_validate_json(a.model_dump_json())
    assert back == a and back.claims[0].citations[1].kind == "fact"


def test_abstain_shape() -> None:
    a = Answer.abstain("not in corpus")
    assert a.abstained and a.claims == [] and a.abstain_reason == "not in corpus"


def test_old_fact_ref_without_metric_loads() -> None:
    from filing_analyst.answers.schema import FactRefModel

    ref = FactRefModel.model_validate(
        {
            "fact_id": "00000000-0000-0000-0000-000000000001",
            "concept": "Revenues",
            "company_cik": "0000320193",
            "period_end": "2024-09-28",
            "value": "1",
            "unit": "USD",
            "filing_accession": "a",
        }
    )
    assert ref.metric is None and ref.fiscal_year is None and ref.fiscal_period is None
