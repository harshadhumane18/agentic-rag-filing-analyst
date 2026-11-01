"""Long-term memories: the user's only write path (explicit save or confirm) and hard delete."""

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field

from filing_analyst.api.errors import ApiError
from filing_analyst.auth.principal import Principal, get_principal
from filing_analyst.memory.store import MAX_CHARS, MemoryRejected, MemoryStore

router = APIRouter(prefix="/api/v1/memories", tags=["memory"])


class MemoryBody(BaseModel):
    content: str = Field(min_length=1, max_length=MAX_CHARS)


def _store(request: Request) -> MemoryStore:
    store: MemoryStore | None = getattr(request.app.state.agent_deps, "memories", None)
    if store is None:
        raise ApiError(503, "memory_unavailable", "Memory is not configured.")
    return store


@router.get("")
async def list_memories(
    request: Request, principal: Principal = Depends(get_principal)
) -> list[dict[str, Any]]:
    return await _store(request).all(principal)


@router.post("", status_code=201)
async def add_memory(
    body: MemoryBody, request: Request, principal: Principal = Depends(get_principal)
) -> dict[str, Any]:
    try:
        return await _store(request).add(principal, body.content)
    except MemoryRejected as e:
        raise ApiError(422, "memory_rejected", f"Not saved: {e}.") from e


@router.delete("/{memory_id}", status_code=204)
async def delete_memory(
    memory_id: UUID, request: Request, principal: Principal = Depends(get_principal)
) -> Response:
    if not await _store(request).delete(principal, memory_id):
        raise ApiError(404, "not_found", "No such memory.")
    return Response(status_code=204)
