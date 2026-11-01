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


class MemorySuggestedEvent(_Event):
    """ "Remember that ...": shown for the user to confirm; nothing is stored until they do."""

    type: Literal["memory_suggested"] = "memory_suggested"
    content: str


class ContextEvent(_Event):
    type: Literal["context"] = "context"
    standalone: str  # the question as the agent understood it (follow-ups rewritten)
    memories: int = 0  # saved memories given to the agent as context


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
    partial: bool = False  # a computation was asked for but only its inputs were verified


class ClaimEvent(_Event):
    """A claim that passed verification, streamed before the answer is assembled (M11)."""

    type: Literal["claim"] = "claim"
    index: int
    text: str
    claim_kind: Literal["numeric", "textual"]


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
    """What failed, as a code and a generic message; the details stay in the logs and on the
    run row (agent_runs.error), never in the stream (M11)."""

    type: Literal["error"] = "error"
    code: str = "internal_error"
    message: str


class RunFinishedEvent(_Event):
    type: Literal["run_finished"] = "run_finished"
    status: str
    steps: int = 0
    tokens: int = 0


AgentEvent = Annotated[
    RunStartedEvent
    | GuardEvent
    | MemorySuggestedEvent
    | ContextEvent
    | PlanEvent
    | ToolCallEvent
    | ToolResultEvent
    | VerifyEvent
    | ClaimEvent
    | ApprovalRequiredEvent
    | AnswerEvent
    | AbstainEvent
    | ErrorEvent
    | RunFinishedEvent,
    Field(discriminator="type"),
]


def to_sse(event: _Event) -> str:
    return f"event: {event.type}\nid: {event.seq}\ndata: {event.model_dump_json()}\n\n"  # type: ignore[attr-defined]
