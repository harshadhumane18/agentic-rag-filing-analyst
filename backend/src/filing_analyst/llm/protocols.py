"""Structural type for anything that can serve chat calls like LlmClient (fakes in tests)."""

from typing import Protocol
from uuid import UUID

from filing_analyst.llm.config import RouteConfig
from filing_analyst.llm.types import ChatRequest, ChatResponse, DataClass


class ChatClient(Protocol):
    async def chat(
        self,
        req: ChatRequest,
        *,
        role: str,
        data_class: DataClass,
        tenant_id: UUID | None = None,
        request_id: str | None = None,
        pin: RouteConfig | None = None,
    ) -> ChatResponse: ...
