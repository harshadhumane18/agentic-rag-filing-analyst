"""Agent run state (LangGraph), evidence and per-run budgets (spec 8.1)."""

from dataclasses import dataclass
from typing import Any, Literal, TypedDict

from pydantic import TypeAdapter

from filing_analyst.answers.schema import CalcRef, ChunkRef, EvidenceRef, FactRefModel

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
    started_at: float = 0.0  # wall clock (time.time()) at run start: survives a resume


def exceeded(b: Budgets, u: Usage, now: float) -> Literal["steps", "tokens", "time"] | None:
    if u.steps >= b.max_steps:
        return "steps"
    if u.tokens >= b.max_tokens:
        return "tokens"
    if now - u.started_at >= b.max_seconds:
        return "time"
    return None


class AgentState(TypedDict, total=False):
    """Checkpointed after every node, so everything here is JSON-shaped."""

    question: str
    history: list[dict[str, str]]  # [summary turn] + recent turns {role, content}
    standalone: str  # the question rewritten to stand alone (follow-ups), else the question
    memories: list[str]  # the user's saved memories relevant to this question (escaped later)
    plan: list[str]
    messages: list[dict[str, Any]]  # the act loop's transcript (llm.types.Message dumps)
    evidence: list[dict[str, Any]]  # evidence_to_dict(...)
    draft: dict[str, Any] | None  # Answer dump before verification
    answer: dict[str, Any] | None  # final Answer dump
    usage: dict[str, float]  # Usage fields
    replanned: bool
    eval_mode: bool
    uncovered: str | None  # ticker of a registrant that isn't ingested yet
    pending: dict[str, Any] | None  # a side-effect tool call awaiting approval
    approval_id: str | None
    route: str
    abstain_reason: str | None


_REF: TypeAdapter[ChunkRef | FactRefModel | CalcRef] = TypeAdapter(EvidenceRef)


def evidence_to_dict(e: Evidence) -> dict[str, Any]:
    return {"id": e.id, "ref": e.ref.model_dump(mode="json"), "text": e.text, "kind": e.source_kind}


def evidence_from_dict(d: dict[str, Any]) -> Evidence:
    return Evidence(d["id"], _REF.validate_python(d["ref"]), d["text"], d["kind"])


def usage_of(state: AgentState) -> Usage:
    u = state.get("usage") or {}
    return Usage(int(u.get("steps", 0)), int(u.get("tokens", 0)), float(u.get("started_at", 0.0)))
