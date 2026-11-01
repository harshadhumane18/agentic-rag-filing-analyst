"""Schema-constrained LLM output: ask with a JSON Schema, validate with Pydantic, retry once.

A reply cut off by max_tokens is retried with twice the budget; a reply that doesn't validate is
retried once with the validation error, so the model can repair it. After that the caller gets a
reason instead of an exception, and decides (the agent abstains, the planner falls back).
"""

from collections.abc import Awaitable, Callable
from typing import Any, Literal

from pydantic import BaseModel, ValidationError

from filing_analyst.llm.types import ChatRequest, ChatResponse, Message

Failure = Literal["invalid_output", "truncated_output"]
MAX_RETRY_TOKENS = 4_000


def inline_refs(schema: dict[str, Any]) -> dict[str, Any]:
    """The schema with every $ref replaced by its definition: not every provider resolves $defs."""
    defs = schema.get("$defs", {})

    def walk(node: Any) -> Any:
        if isinstance(node, dict):
            if "$ref" in node:
                return walk(defs[node["$ref"].rsplit("/", 1)[-1]])
            return {k: walk(v) for k, v in node.items() if k != "$defs"}
        if isinstance(node, list):
            return [walk(v) for v in node]
        return node

    out: dict[str, Any] = walk(schema)
    return out


def require_all(schema: dict[str, Any]) -> dict[str, Any]:
    """Every object property listed as required, like OpenAI strict mode: constrained decoders
    (Ollama) only force required keys. Replies are still validated leniently, with defaults."""

    def walk(node: Any) -> Any:
        if isinstance(node, dict):
            out = {k: walk(v) for k, v in node.items()}
            if out.get("type") == "object" and isinstance(out.get("properties"), dict):
                out["required"] = list(out["properties"])
            return out
        if isinstance(node, list):
            return [walk(v) for v in node]
        return node

    result: dict[str, Any] = walk(schema)
    return result


def _error_summary(exc: ValidationError | ValueError) -> str:
    if isinstance(exc, ValidationError):
        text = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors())
    else:
        text = "not valid JSON"
    return text[:300]


async def structured[T: BaseModel](
    chat: Callable[[ChatRequest], Awaitable[ChatResponse]], req: ChatRequest, model: type[T]
) -> tuple[T | None, list[ChatResponse], Failure | None]:
    """(object, every response for usage accounting, failure reason)."""
    schema = require_all(inline_refs(model.model_json_schema()))
    req = req.model_copy(update={"response_format": "json_object", "json_schema": schema})
    responses: list[ChatResponse] = []
    failure: Failure | None = None
    for attempt in range(2):
        resp = await chat(req)
        responses.append(resp)
        try:
            return model.model_validate_json(resp.content or ""), responses, None
        except (ValidationError, ValueError) as exc:
            if resp.finish_reason == "length":
                failure = "truncated_output"
                budget = min((req.max_tokens or 1_000) * 2, MAX_RETRY_TOKENS)
                req = req.model_copy(update={"max_tokens": budget})
            else:
                failure = "invalid_output"
                if attempt == 0:
                    repair = (
                        f"Your previous reply was invalid: {_error_summary(exc)}. "
                        "Reply again with JSON matching the schema."
                    )
                    req = req.model_copy(
                        update={
                            "messages": [
                                *req.messages,
                                Message(role="assistant", content=(resp.content or "")[:2_000]),
                                Message(role="user", content=repair),
                            ]
                        }
                    )
    return None, responses, failure
