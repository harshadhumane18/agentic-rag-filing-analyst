import json
from typing import Any

from pydantic import BaseModel

from filing_analyst.llm.structured import inline_refs, structured
from filing_analyst.llm.types import ChatRequest, ChatResponse, Message


class Out(BaseModel):
    n: int


def resp(content: str, finish: str = "stop") -> ChatResponse:
    return ChatResponse(
        content=content,
        tool_calls=[],
        finish_reason=finish,
        usage=None,
        provider="p",
        model="m",
        latency_ms=1,
    )


class Scripted:
    def __init__(self, *rs: ChatResponse) -> None:
        self.rs, self.reqs = list(rs), []

    async def __call__(self, req: ChatRequest) -> ChatResponse:
        self.reqs.append(req)
        return self.rs.pop(0)


REQ = ChatRequest(
    messages=[Message(role="user", content="give n")], response_format="json_object", max_tokens=100
)


async def test_sends_schema() -> None:
    chat = Scripted(resp('{"n": 1}'))
    obj, rs, why = await structured(chat, REQ, Out)
    assert obj == Out(n=1) and len(rs) == 1 and why is None
    assert chat.reqs[0].json_schema == {**Out.model_json_schema(), "required": ["n"]}


async def test_structured_repairs_once() -> None:
    chat = Scripted(resp('{"n": "lots"}'), resp('{"n": 2}'))
    obj, rs, why = await structured(chat, REQ, Out)
    assert obj == Out(n=2) and len(rs) == 2 and why is None
    repair = chat.reqs[1].messages[-1]
    assert repair.role == "user" and "invalid" in (repair.content or "")
    assert chat.reqs[1].messages[-2].role == "assistant"


async def test_structured_length_retry_doubles_tokens() -> None:
    chat = Scripted(resp('{"n": ', finish="length"), resp('{"n": 3}'))
    obj, _, _ = await structured(chat, REQ, Out)
    assert obj == Out(n=3) and chat.reqs[1].max_tokens == 200


async def test_structured_gives_up_with_reason() -> None:
    chat = Scripted(resp("nope"), resp("still nope"))
    obj, rs, why = await structured(chat, REQ, Out)
    assert obj is None and len(rs) == 2 and why == "invalid_output"
    chat = Scripted(resp("{", finish="length"), resp("{", finish="length"))
    assert (await structured(chat, REQ, Out))[2] == "truncated_output"


def test_inline_refs_removes_defs() -> None:
    class Inner(BaseModel):
        a: int

    class Outer(BaseModel):
        items: list[Inner]

    schema = inline_refs(Outer.model_json_schema())
    assert "$defs" not in json.dumps(schema) and "$ref" not in json.dumps(schema)
    assert schema["properties"]["items"]["items"]["properties"]["a"]["type"] == "integer"


_: Any = None


async def test_sent_schema_requires_every_field() -> None:
    """Constrained decoders (Ollama) only force keys listed as required; defaults would let the
    model emit one key and stop."""

    class Inner(BaseModel):
        a: int = 0

    class Loose(BaseModel):
        n: int = 0
        items: list[Inner] = []

    chat = Scripted(resp('{"n": 1}'))
    obj, _, _ = await structured(chat, REQ, Loose)
    sent = chat.reqs[0].json_schema or {}
    assert sorted(sent["required"]) == ["items", "n"]
    assert sent["properties"]["items"]["items"]["required"] == ["a"]
    assert obj == Loose(n=1)  # validation stays lenient
