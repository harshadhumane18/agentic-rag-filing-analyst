"""Team-private notes: upload (202 + background ingestion), tag suggestions, list, delete."""

import asyncio
import re
from collections import Counter
from pathlib import Path
from typing import Annotated, Any
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, File, Form, Request, Response, UploadFile
from pydantic import BaseModel, Field
from pypdf.errors import PyPdfError
from sqlalchemy import text

from filing_analyst import audit
from filing_analyst.api.errors import ApiError
from filing_analyst.api.rate_limit import check_rate
from filing_analyst.audit import client_ip
from filing_analyst.auth.principal import Principal, get_principal, principal_session
from filing_analyst.config import Settings
from filing_analyst.jobs.queue import enqueue
from filing_analyst.notes.pipeline import note_path
from filing_analyst.notes.safety import PdfRejected, extract_pdf, extract_text, is_pdf

router = APIRouter(prefix="/api/v1/notes", tags=["notes"])
MAX_BYTES = 2 * 1024 * 1024
LIST_NOTES = text(
    "select id, title, filename, company_cik, fiscal_year, status, pii_redactions, "
    "injection_flagged, injection_reasons, error, created_at from notes order by created_at desc"
)
GET_NOTE = text(
    "select id, title, filename, company_cik, fiscal_year, status, pii_redactions, "
    "injection_flagged, injection_reasons, error, created_at from notes where id = :i"
)


def _write_upload(path: Path, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")


def _note(row: Any) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "title": row.title,
        "filename": row.filename,
        "company_cik": row.company_cik,
        "fiscal_year": row.fiscal_year,
        "status": row.status,
        "pii_redactions": row.pii_redactions,
        "injection_flagged": row.injection_flagged,
        "injection_reasons": list(row.injection_reasons),
        "error": row.error,
        "created_at": row.created_at.isoformat(),
    }


def _pdf_slots(request: Request) -> asyncio.Semaphore:
    state = request.app.state
    if getattr(state, "pdf_slots", None) is None:
        state.pdf_slots = asyncio.Semaphore(state.settings.pdf_concurrency)
    slots: asyncio.Semaphore = state.pdf_slots
    return slots


@router.post("", status_code=202)
async def upload_note(
    request: Request,
    file: Annotated[UploadFile, File()],
    title: Annotated[str, Form(min_length=1, max_length=200)],
    company: Annotated[str, Form(min_length=1, max_length=10)],
    fiscal_year: Annotated[int | None, Form(ge=1990, le=2100)] = None,
    principal: Principal = Depends(get_principal),
) -> dict[str, Any]:
    settings: Settings = request.app.state.settings
    raw = await file.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ApiError(413, "note_too_large", "Notes are limited to 2 MB.")
    wait = await check_rate(
        request.app.state.sessionmaker,
        principal,
        "upload",
        per_user=settings.rate_upload_per_user_per_min,
        per_team=settings.rate_upload_per_team_per_min,
    )
    if wait:
        raise ApiError(
            429,
            "rate_limited",
            f"Too many uploads right now. Try again in {wait} seconds.",
            headers={"Retry-After": str(wait)},
        )
    name, mime = file.filename or "", file.content_type or ""
    try:
        if is_pdf(name, mime):  # a child process with page, memory, output and time limits,
            async with _pdf_slots(request):  # a few at a time (they share the thread pool)
                body = await asyncio.to_thread(
                    extract_pdf,
                    raw,
                    settings.max_pdf_pages,
                    settings.pdf_timeout_s,
                    settings.pdf_memory_mb,
                    settings.max_note_chars,
                )
        else:
            body = await asyncio.to_thread(extract_text, raw, name, mime)
        if len(body) > settings.max_note_chars:
            raise PdfRejected("too_much_text")
    except PdfRejected as exc:
        if exc.reason == "too_much_text":
            raise ApiError(
                413,
                "note_too_large",
                f"Notes are limited to {settings.max_note_chars:,} characters.",
            ) from exc
        if exc.reason == "not_a_pdf":
            raise ApiError(415, "unsupported_media", "That file is not a PDF.") from exc
        if exc.reason == "too_many_pages":
            raise ApiError(
                413, "too_many_pages", f"PDF notes are limited to {settings.max_pdf_pages} pages."
            ) from exc
        raise ApiError(422, "unreadable_pdf", "The PDF could not be read.") from exc
    except UnicodeDecodeError as exc:
        raise ApiError(422, "invalid_encoding", "Text notes must be UTF-8.") from exc
    except PyPdfError as exc:
        raise ApiError(422, "unreadable_pdf", "The PDF could not be read.") from exc
    except ValueError as exc:
        raise ApiError(422, "unsupported_type", "Upload .txt, .md or .pdf notes.") from exc
    if not body.strip():
        raise ApiError(422, "empty_note", "The note contains no text.")

    note_id = uuid4()
    async with principal_session(request, principal) as s:
        cik = (
            await s.execute(text("select cik from companies where ticker = :t"), {"t": company})
        ).scalar()
        if cik is None:
            raise ApiError(422, "unknown_company", f"{company} is not in the corpus.")
        path = note_path(settings.data_dir, principal.tenant_id, note_id)
        await asyncio.to_thread(_write_upload, path, body)
        await s.execute(
            text(
                "insert into notes (id, tenant_id, created_by, title, filename, mime, company_cik, "
                "fiscal_year) values (:i, :t, :u, :title, :fn, :m, :c, :fy)"
            ),
            {
                "i": note_id,
                "t": principal.tenant_id,
                "u": principal.user_id,
                "title": title,
                "fn": file.filename or "note",
                "m": file.content_type or "text/plain",
                "c": cik,
                "fy": fiscal_year,
            },
        )
    await enqueue(
        request.app.state.sessionmaker,
        kind="ingest_note",
        payload={"note_id": str(note_id)},
        idempotency_key=f"note:{note_id}",
        tenant_id=principal.tenant_id,
        requested_by=principal.user_id,
    )
    return {"id": str(note_id), "status": "pending"}


class SuggestIn(BaseModel):
    text: str = Field(min_length=1, max_length=200_000)


@router.post("/suggest-tags")
async def suggest_tags(
    body: SuggestIn, request: Request, principal: Principal = Depends(get_principal)
) -> dict[str, Any]:
    async with principal_session(request, principal) as s:
        companies = (await s.execute(text("select ticker, name from companies"))).all()
    hits: Counter[str] = Counter()
    for c in companies:
        hits[str(c.ticker)] += len(re.findall(rf"\b{re.escape(str(c.ticker))}\b", body.text))
        first = str(c.name).split()[0] if c.name else ""
        if len(first) > 3:
            hits[str(c.ticker)] += len(re.findall(rf"\b{re.escape(first)}\b", body.text, re.I))
    years = re.findall(r"(?:FY\s?)?(20\d\d)\b", body.text)
    company = max(hits, key=lambda t: hits[t]) if hits and max(hits.values()) > 0 else None
    year = Counter(years).most_common(1)[0][0] if years else None
    return {"company": company, "fiscal_year": int(year) if year else None}


@router.get("")
async def list_notes(
    request: Request, principal: Principal = Depends(get_principal)
) -> list[dict[str, Any]]:
    async with principal_session(request, principal) as s:
        rows = (await s.execute(LIST_NOTES)).all()
    return [_note(r) for r in rows]


@router.get("/{note_id}")
async def get_note(
    note_id: UUID, request: Request, principal: Principal = Depends(get_principal)
) -> dict[str, Any]:
    async with principal_session(request, principal) as s:
        row = (await s.execute(GET_NOTE, {"i": note_id})).first()
    if row is None:
        raise ApiError(404, "not_found", "Note not found.")
    return _note(row)


@router.delete("/{note_id}", status_code=204)
async def delete_note(
    note_id: UUID, request: Request, principal: Principal = Depends(get_principal)
) -> Response:
    async with principal_session(request, principal) as s:
        hit = (
            await s.execute(text("delete from notes where id = :i returning id"), {"i": note_id})
        ).first()
        if hit is not None:
            await audit.record(
                s, "note.delete", tenant_id=principal.tenant_id, actor=principal.user_id,
                target=str(note_id), ip=client_ip(request),
            )  # fmt: skip
    if hit is None:
        raise ApiError(404, "not_found", "Note not found.")
    settings: Settings = request.app.state.settings
    path = note_path(settings.data_dir, principal.tenant_id, note_id)
    await asyncio.to_thread(path.unlink, missing_ok=True)  # never keep un-redacted uploads
    return Response(status_code=204)
