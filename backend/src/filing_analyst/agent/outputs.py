"""The JSON shapes the agent asks LLMs for. Sent as JSON Schema (field descriptions are the
instructions) and validated on the way back (llm/structured.py)."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class _Out(BaseModel):
    model_config = ConfigDict(extra="ignore")


class PlanOut(_Out):
    # lengths are capped by the caller: an extra step isn't worth a repair round-trip
    steps: list[str] = Field(default=[], description="At most 5 short steps.")
    companies: list[str] = Field(
        default=[], description="Every company or ticker the question is about, as written."
    )


class RewriteOut(_Out):
    question: str = Field(description="The latest question, rewritten to stand alone.")


class DraftClaimOut(_Out):
    text: str = Field(description="One sentence.")
    kind: Literal["numeric", "textual"]
    # ints too: plain-JSON-mode models number passages (naive baseline: [1, 2])
    citations: list[str | int] = Field(description="Ids of the evidence that supports this claim.")


class DraftOut(_Out):
    # Field order is generation order under constrained decoding: draft the claims first, decide
    # to abstain last (abstain-first made the local model abstain on evidence it had).
    claims: list[DraftClaimOut] = []
    final_claim: int | None = Field(
        default=None,
        description="0-based index of the claim that states exactly what the question asks "
        "(e.g. the margin, the growth rate, the difference).",
    )
    leader: str | None = Field(
        default=None,
        description='For "which is higher/larger" questions: the company that ranks first.',
    )
    abstain: bool = Field(
        default=False, description="True only if the evidence doesn't answer the question."
    )
    abstain_reason: str | None = None

    @field_validator("abstain_reason", "leader")
    @classmethod
    def _blank_is_none(cls, v: str | None) -> str | None:
        # schema-forced keys come back as "" when the model has nothing to say
        return v.strip() or None if v is not None else None
