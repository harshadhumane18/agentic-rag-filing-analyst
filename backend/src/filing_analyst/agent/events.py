"""AgentEvent: the streamed contract for the live "agent steps" view (spec 8.1, 15)."""

from datetime import UTC, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from filing_analyst.answers.schema import Answer


class _Event(BaseModel):
    model_config = ConfigDict(frozen=True)

    run_id: UUID
    seq: int
    ts: datetime = Field(default_factory=lambda: datetime.now(UTC))


class RunStartedEvent(_Event):
    type: Literal["run_started"] = "run_started"
    question: str


class GuardEvent(_Event):
    type: Literal["guard"] = "guard"
    passed: bool
    reason: str | None = None


class PlanEvent(_Event):
    type: Literal["plan"] = "plan"
    steps: list[str]


class ToolCallEvent(_Event):
    type: Literal["tool_call"] = "tool_call"
    name: str
    args: dict[str, Any]


class ToolResultEvent(_Event):
    type: Literal["tool_result"] = "tool_result"
    name: str
    ok: bool
    summary: str
    evidence_ids: list[str] = []


class VerifyEvent(_Event):
    type: Literal["verify"] = "verify"
    verified: int
    removed: list[str] = []
    unverified_notes: list[str] = []


class ApprovalRequiredEvent(_Event):
    type: Literal["approval_required"] = "approval_required"
    approval_id: UUID
    tool: str
    args: dict[str, Any]
    inline: bool


class AnswerEvent(_Event):
    type: Literal["answer"] = "answer"
    answer: Answer


class AbstainEvent(_Event):
    type: Literal["abstain"] = "abstain"
    reason: str


class ErrorEvent(_Event):
    type: Literal["error"] = "error"
    message: str


class RunFinishedEvent(_Event):
    type: Literal["run_finished"] = "run_finished"
    status: str
    steps: int = 0
    tokens: int = 0


AgentEvent = Annotated[
    RunStartedEvent
    | GuardEvent
    | PlanEvent
    | ToolCallEvent
    | ToolResultEvent
    | VerifyEvent
    | ApprovalRequiredEvent
    | AnswerEvent
    | AbstainEvent
    | ErrorEvent
    | RunFinishedEvent,
    Field(discriminator="type"),
]


def to_sse(event: _Event) -> str:
    return f"event: {event.type}\nid: {event.seq}\ndata: {event.model_dump_json()}\n\n"  # type: ignore[attr-defined]
