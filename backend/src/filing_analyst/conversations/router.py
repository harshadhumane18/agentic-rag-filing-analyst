"""Conversations and their messages: private to one user inside one team (RLS)."""

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import text

from filing_analyst import audit
from filing_analyst.api.errors import ApiError
from filing_analyst.audit import client_ip
from filing_analyst.auth.principal import Principal, get_principal, principal_session

router = APIRouter(prefix="/api/v1/conversations", tags=["conversations"])


class TitleBody(BaseModel):
    title: str = Field(min_length=1, max_length=200)


def _conv(r: Any) -> dict[str, Any]:
    return {
        "id": str(r.id),
        "title": r.title,
        "created_at": r.created_at.isoformat(),
        "updated_at": r.updated_at.isoformat(),
    }


@router.get("")
async def list_conversations(
    request: Request, principal: Principal = Depends(get_principal)
) -> list[dict[str, Any]]:
    async with principal_session(request, principal) as s:
        rows = await s.execute(
            text(
                "select id, title, created_at, updated_at from conversations "
                "order by updated_at desc limit 200"
            )
        )
        return [_conv(r) for r in rows]


@router.post("", status_code=201)
async def create_conversation(
    body: TitleBody, request: Request, principal: Principal = Depends(get_principal)
) -> dict[str, Any]:
    async with principal_session(request, principal) as s:
        row = (
            await s.execute(
                text(
                    "insert into conversations (tenant_id, user_id, title) values (:t, :u, :ti) "
                    "returning id, title, created_at, updated_at"
                ),
                {"t": principal.tenant_id, "u": principal.user_id, "ti": body.title},
            )
        ).one()
        return _conv(row)


@router.patch("/{conversation_id}")
async def rename_conversation(
    conversation_id: UUID,
    body: TitleBody,
    request: Request,
    principal: Principal = Depends(get_principal),
) -> dict[str, Any]:
    async with principal_session(request, principal) as s:
        row = (
            await s.execute(
                text(
                    "update conversations set title = :ti, updated_at = now() where id = :i "
                    "returning id, title, created_at, updated_at"
                ),
                {"ti": body.title, "i": conversation_id},
            )
        ).first()
    if row is None:
        raise ApiError(404, "not_found", "conversation not found")
    return _conv(row)


@router.delete("/{conversation_id}", status_code=204)
async def delete_conversation(
    conversation_id: UUID, request: Request, principal: Principal = Depends(get_principal)
) -> Response:
    async with principal_session(request, principal) as s:
        gone = (
            await s.execute(
                text("delete from conversations where id = :i returning id"), {"i": conversation_id}
            )
        ).first()
        if gone is not None:
            await audit.record(
                s, "conversation.delete", tenant_id=principal.tenant_id, actor=principal.user_id,
                target=str(conversation_id), ip=client_ip(request),
            )  # fmt: skip
    if gone is None:
        raise ApiError(404, "not_found", "conversation not found")
    return Response(status_code=204)


@router.get("/{conversation_id}/messages")
async def list_messages(
    conversation_id: UUID, request: Request, principal: Principal = Depends(get_principal)
) -> list[dict[str, Any]]:
    async with principal_session(request, principal) as s:
        found = await s.scalar(
            text("select 1 from conversations where id = :i"), {"i": conversation_id}
        )
        if found is None:
            raise ApiError(404, "not_found", "conversation not found")
        rows = await s.execute(
            text(
                "select id, role, content, run_id, created_at from messages "
                "where conversation_id = :i order by created_at"
            ),
            {"i": conversation_id},
        )
        return [
            {
                "id": str(r.id),
                "role": r.role,
                "content": r.content,
                "run_id": str(r.run_id) if r.run_id else None,
                "created_at": r.created_at.isoformat(),
            }
            for r in rows
        ]
