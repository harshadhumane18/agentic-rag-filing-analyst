"""ingest_note: redact → scan → chunk (team-note header) → embed → tenant-scoped write."""

import asyncio
import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from filing_analyst.db.tenant import tenant_session
from filing_analyst.ingest.chunking import MAX_CHARS, ChunkDraft, Strategy
from filing_analyst.ingest.embed import Embedder
from filing_analyst.ingest.store import DocumentRow, write_document
from filing_analyst.ingest.version import PARSER_VERSION
from filing_analyst.jobs.worker import JobContext
from filing_analyst.notes.safety import InjectionScanner, PiiRedactor

STRATEGIES: tuple[Strategy, ...] = ("fixed", "section", "section_tables")


@dataclass(frozen=True)
class NoteDeps:
    sm: async_sessionmaker[AsyncSession]  # fa_worker
    embedder: Embedder
    data_dir: Path


def note_path(data_dir: Path, tenant_id: UUID, note_id: UUID) -> Path:
    return data_dir / "notes" / str(tenant_id) / f"{note_id}.txt"


def _paragraph_chunks(body: str) -> list[tuple[str, int, int]]:
    """Pack blank-line paragraphs to <= MAX_CHARS; offsets point into body."""
    out: list[tuple[str, int, int]] = []
    start = end = None
    pos = 0
    for para in body.split("\n\n"):
        p_start, p_end = pos, pos + len(para)
        pos = p_end + 2
        if not para.strip():
            continue
        if start is not None and end is not None and p_end - start > MAX_CHARS:
            out.append((body[start:end], start, end))
            start = None
        while p_end - p_start > MAX_CHARS:  # a single huge paragraph
            cut = body.rfind(" ", p_start + MAX_CHARS // 2, p_start + MAX_CHARS)
            cut = cut if cut > p_start else p_start + MAX_CHARS
            out.append((body[p_start:cut], p_start, cut))
            p_start = cut + 1
        start = p_start if start is None else start
        end = p_end
    if start is not None and end is not None:
        out.append((body[start:end], start, end))
    return [(t.strip(), s, e) for t, s, e in out if t.strip()]


async def ingest_note(deps: NoteDeps, ctx: JobContext) -> None:
    note_id, tenant_id = UUID(ctx.payload["note_id"]), ctx.tenant_id
    if tenant_id is None:
        raise ValueError("ingest_note requires a tenant")
    async with tenant_session(deps.sm, tenant_id=tenant_id, user_id=None) as s:
        note = (
            await s.execute(
                text(
                    "select n.title, n.company_cik, n.fiscal_year, c.ticker from notes n "
                    "join companies c on c.cik = n.company_cik where n.id = :i"
                ),
                {"i": note_id},
            )
        ).first()
    path = note_path(deps.data_dir, tenant_id, note_id)
    if note is None:  # deleted before ingestion: clean up and finish (no retry storm)
        await asyncio.to_thread(path.unlink, missing_ok=True)
        return
    try:
        raw_text = await asyncio.to_thread(path.read_text, encoding="utf-8")
        redacted, pii = PiiRedactor().redact(raw_text)
        reasons = InjectionScanner().scan(redacted)
        header = (
            f"[Team note · {note.ticker}"
            + (f" FY{note.fiscal_year}" if note.fiscal_year else "")
            + f" · {note.title}]"
        )
        pieces = _paragraph_chunks(redacted)
        vectors = await asyncio.to_thread(
            deps.embedder.embed_documents, [f"{header}\n{t}" for t, _, _ in pieces]
        )
        chunks = [
            ChunkDraft(strategy, i, "text", t, f"{header}\n{t}", s, e, "note", None)
            for strategy in STRATEGIES
            for i, (t, s, e) in enumerate(pieces)
        ]
        row = DocumentRow(
            "team_note",
            tenant_id,
            None,
            note_id,
            note.title,
            note.company_cik,
            note.fiscal_year,
            None,
            None,
            None,
            redacted,
            hashlib.sha256(redacted.encode()).digest(),
            PARSER_VERSION,
            list(STRATEGIES),
        )
        await write_document(deps.sm, row, [], [], chunks, vectors * len(STRATEGIES))
        async with tenant_session(deps.sm, tenant_id=tenant_id, user_id=None) as s:
            await s.execute(
                text(
                    "update notes set status = 'ready', pii_redactions = :p, "
                    "injection_flagged = :f, injection_reasons = cast(:r as jsonb), error = null "
                    "where id = :i"
                ),
                {
                    "p": pii,
                    "f": bool(reasons),
                    "r": json.dumps(reasons),
                    "i": note_id,
                },
            )
        await asyncio.to_thread(path.unlink, missing_ok=True)
    except Exception as exc:
        async with tenant_session(deps.sm, tenant_id=tenant_id, user_id=None) as s:
            await s.execute(
                text("update notes set status = 'failed', error = :e where id = :i"),
                {"e": f"{type(exc).__name__}: {exc}"[:500], "i": note_id},
            )
        if ctx.final_attempt:  # never leave un-redacted uploads behind after giving up
            await asyncio.to_thread(path.unlink, missing_ok=True)
        raise
    await ctx.progress({"chunks": len(pieces), "pii_redactions": pii, "injection_flags": reasons})
