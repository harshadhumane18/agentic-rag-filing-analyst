"""Agent run state (LangGraph), evidence and per-run budgets (spec 8.1)."""

from dataclasses import dataclass
from typing import Any, Literal, TypedDict

from filing_analyst.answers.schema import Answer, CalcRef, ChunkRef, FactRefModel

EvidenceKind = Literal["filing", "team_note", "fact", "calc"]


@dataclass(frozen=True)
class Evidence:
    id: str  # E1, E2, ... in the order gathered; the LLM cites these
    ref: ChunkRef | FactRefModel | CalcRef
    text: str
    source_kind: EvidenceKind


@dataclass(frozen=True)
class Budgets:
    max_steps: int = 8
    max_tokens: int = 10_000
    max_seconds: float = 90.0


@dataclass(frozen=True)
class Usage:
    steps: int = 0
    tokens: int = 0
    started_at: float = 0.0  # time.monotonic() at run start


def exceeded(b: Budgets, u: Usage, now: float) -> Literal["steps", "tokens", "time"] | None:
    if u.steps >= b.max_steps:
        return "steps"
    if u.tokens >= b.max_tokens:
        return "tokens"
    if now - u.started_at >= b.max_seconds:
        return "time"
    return None


class AgentState(TypedDict, total=False):
    run_id: str
    question: str
    history: list[dict[str, str]]  # prior conversation turns {role, content}
    plan: list[str]
    messages: list[dict[str, Any]]  # the act loop's LLM transcript
    evidence: list[Evidence]
    draft: Answer | None
    answer: Answer | None
    usage: Usage
    replanned: bool
    eval_mode: bool
    abstain_reason: str | None
