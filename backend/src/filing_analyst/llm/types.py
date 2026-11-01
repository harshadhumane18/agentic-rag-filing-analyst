"""Provider-neutral chat types (OpenAI Chat Completions shaped)."""

from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict


class DataClass(StrEnum):
    """PUBLIC: only SEC content + our prompts. PRIVATE: anything user-originated."""

    PUBLIC = "public"
    PRIVATE = "private"


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


class ToolCall(_Frozen):
    id: str
    name: str
    arguments: dict[str, Any]


class Message(_Frozen):
    role: Literal["system", "user", "assistant", "tool"]
    content: str | None = None
    tool_calls: list[ToolCall] | None = None
    tool_call_id: str | None = None


class ToolSpec(_Frozen):
    name: str
    description: str
    parameters: dict[str, Any]


class ChatRequest(_Frozen):
    messages: list[Message]
    tools: list[ToolSpec] | None = None
    tool_choice: Literal["auto", "none", "required"] | None = None
    response_format: Literal["json_object"] | None = None
    # JSON Schema for the reply; sent as `json_schema` to providers that support it, otherwise
    # the request falls back to plain JSON mode (the caller validates either way)
    json_schema: dict[str, Any] | None = None
    temperature: float = 0.0
    max_tokens: int | None = None
    # Reasoning models (gpt-oss) count hidden reasoning against max_tokens: "low" keeps short
    # structured outputs from being truncated. Sent only to providers that accept it.
    reasoning_effort: Literal["low", "medium", "high"] | None = None


class Usage(_Frozen):
    input_tokens: int
    output_tokens: int


class ChatResponse(_Frozen):
    content: str | None
    tool_calls: list[ToolCall]
    finish_reason: str | None
    usage: Usage | None
    provider: str
    model: str
    latency_ms: int
    cached: bool = False
    # (remaining requests, remaining tokens, seconds until tokens reset), from response headers
    rate_limit: tuple[int | None, int | None, float | None] | None = None
