"""Record/replay ChatClients for the smoke gate: responses keyed by cache_key(pin, request)."""

from pathlib import Path
from typing import Any

from filing_analyst.llm.cache import cache_key
from filing_analyst.llm.config import RouteConfig
from filing_analyst.llm.protocols import ChatClient
from filing_analyst.llm.types import ChatRequest, ChatResponse


class StaleSmokeFixturesError(RuntimeError):  # not ValueError: the runner must not swallow it
    pass


def fixture_key(req: ChatRequest, role: str, pin: RouteConfig | None) -> str:
    return cache_key(pin.provider, pin.model, req) if pin else cache_key("unpinned", role, req)


class RecordingChatClient:
    def __init__(self, inner: ChatClient, directory: Path) -> None:
        self._inner, self._dir = inner, directory

    async def chat(self, req: ChatRequest, *, role: str, **kw: Any) -> ChatResponse:
        path = self._dir / f"{fixture_key(req, role, kw.get('pin'))}.json"
        if path.exists():  # re-recording only spends quota on new or changed requests
            return ChatResponse.model_validate_json(path.read_text())
        resp = await self._inner.chat(req, role=role, **kw)
        self._dir.mkdir(parents=True, exist_ok=True)
        path.write_text(resp.model_dump_json(indent=1) + "\n")
        return resp


class FixtureChatClient:
    def __init__(self, directory: Path) -> None:
        self._dir = directory

    async def chat(self, req: ChatRequest, *, role: str, **kw: Any) -> ChatResponse:
        path = self._dir / f"{fixture_key(req, role, kw.get('pin'))}.json"
        if not path.exists():
            raise StaleSmokeFixturesError("re-record required: make eval-record-smoke")
        return ChatResponse.model_validate_json(path.read_text())
