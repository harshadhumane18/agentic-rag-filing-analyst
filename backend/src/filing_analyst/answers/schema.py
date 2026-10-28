"""Answer contract (roadmap §2): claims with citations to filing chunks, XBRL facts or
sandboxed calculations."""

from datetime import date
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


class ChunkRef(_Frozen):
    kind: Literal["chunk"] = "chunk"
    chunk_id: UUID
    document_id: UUID
    char_start: int
    char_end: int
    source_kind: Literal["filing", "team_note"]


class FactRefModel(_Frozen):
    kind: Literal["fact"] = "fact"
    fact_id: UUID
    concept: str
    company_cik: str
    period_end: date
    value: Decimal
    unit: str
    filing_accession: str
    # what the agent asked for; optional so checkpoints from before M9 still load
    metric: str | None = None
    fiscal_year: int | None = None
    fiscal_period: str | None = None


class CalcRef(_Frozen):
    """A sandboxed calculation over cited facts or table cells (never team-note figures)."""

    kind: Literal["calc"] = "calc"
    expr: str
    inputs: dict[str, str]  # variable -> evidence id (E#) of a fact or filing table chunk
    result: Decimal


EvidenceRef = Annotated[ChunkRef | FactRefModel | CalcRef, Field(discriminator="kind")]


class Claim(_Frozen):
    text: str
    kind: Literal["numeric", "textual"]
    citations: list[EvidenceRef] = []
    verified: bool = False
    unverified_note: str | None = None


class Answer(_Frozen):
    answer_markdown: str
    claims: list[Claim] = []
    confidence: float = Field(ge=0, le=1)
    abstained: bool
    abstain_reason: str | None = None
    as_of: Literal["as_reported", "latest"] | None = None
    # which claim states the asked-for value (graded in evals), and for "which is higher"
    # questions the company named first; partial = the asked-for computation wasn't verified
    final_claim: int | None = None
    leader: str | None = None
    partial: bool = False

    @classmethod
    def abstain(cls, reason: str) -> "Answer":
        return cls(
            answer_markdown=f"I can't answer that from the available filings ({reason}).",
            confidence=0.0,
            abstained=True,
            abstain_reason=reason,
        )
