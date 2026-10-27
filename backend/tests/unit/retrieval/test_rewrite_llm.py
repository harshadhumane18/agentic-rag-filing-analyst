import json
from typing import Any

import pytest

from filing_analyst.llm.errors import ErrorKind, ProviderError
from filing_analyst.llm.types import ChatResponse, DataClass
from filing_analyst.retrieval.rewrite import llm_rewrite


class Llm:
    def __init__(self, content: str | None = None, error: Exception | None = None) -> None:
        self.content, self.error, self.reqs = content, error, []

    async def chat(self, req: Any, **kw: Any) -> ChatResponse:
        self.reqs.append((req, kw))
        if self.error:
            raise self.error
        return ChatResponse(
            content=self.content,
            tool_calls=[],
            finish_reason="stop",
            usage=None,
            provider="f",
            model="m",
            latency_ms=1,
        )


async def test_parses_queries_with_low_reasoning_effort() -> None:
    llm = Llm(json.dumps({"queries": ["apple services revenue", " ", "iphone sales", "a", "b"]}))
    assert await llm_rewrite(llm, "q", DataClass.PUBLIC) == [
        "apple services revenue",
        "iphone sales",
        "a",
    ]
    req, kw = llm.reqs[0]
    assert req.reasoning_effort == "low" and kw["role"] == "fast"


async def test_invalid_json_rejection_means_no_extra_queries() -> None:
    err = ProviderError("groq", ErrorKind.BAD_REQUEST, 400, detail="json_validate_failed")
    assert await llm_rewrite(Llm(error=err), "q", DataClass.PUBLIC) == []
    with pytest.raises(ProviderError):
        await llm_rewrite(
            Llm(error=ProviderError("groq", ErrorKind.AUTH, 401)), "q", DataClass.PUBLIC
        )
