"""Atomic document writes: document + sections + tables + chunks (with vectors) in ONE
transaction. Same content hash + parser version → no-op; otherwise the old version is
replaced (cascade). A crash mid-write leaves nothing behind."""

import json
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import date
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from filing_analyst.db.tenant import tenant_session
from filing_analyst.ingest.chunking import ChunkDraft
from filing_analyst.ingest.sections import Section
from filing_analyst.ingest.tables import Cell, ParsedTable, render_table

CHUNK_BATCH = 500

FIND_BY_FILING = text(
    "select id, content_hash, parser_version, strategies from documents where filing_accession = :k"
)
FIND_BY_NOTE = text(
    "select id, content_hash, parser_version, strategies from documents where note_id = :k"
)
INSERT_DOCUMENT = text(
    "insert into documents (tenant_id, source_kind, filing_accession, note_id, title, "
    "company_cik, fiscal_year, fiscal_period, form, filed_date, text, content_hash, "
    "parser_version, strategies) values (:tenant_id, :source_kind, :filing_accession, :note_id, "
    ":title, :company_cik, :fiscal_year, :fiscal_period, :form, :filed_date, :text, :content_hash, "
    ":parser_version, :strategies) returning id"
)
INSERT_SECTION = text(
    "insert into sections (document_id, key, title, ordinal, char_start, char_end) "
    "values (:d, :key, :title, :ordinal, :char_start, :char_end)"
)
INSERT_TABLE = text(
    "insert into filing_tables (document_id, section_key, ordinal, caption, scale, unit, grid, "
    "text_rendering, char_start, char_end) values (:d, :sk, :o, :c, :sc, :u, cast(:g as jsonb), "
    ":tr, :cs, :ce) returning id"
)
INSERT_CHUNK = text(
    "insert into chunks (document_id, tenant_id, strategy, ordinal, kind, text, embed_text, "
    "char_start, char_end, section_key, table_id, company_cik, form, fiscal_year, fiscal_period, "
    "filed_date, source_kind, embedding) values (:d, :t, :st, :o, :k, :tx, :et, :cs, :ce, :sk, "
    ":tid, :cik, :f, :fy, :fp, :fd, :src, cast(:e as vector))"
)


@dataclass(frozen=True)
class DocumentRow:
    source_kind: str  # 'filing' | 'team_note'
    tenant_id: UUID | None
    filing_accession: str | None
    note_id: UUID | None
    title: str
    company_cik: str | None
    fiscal_year: int | None
    fiscal_period: str | None
    form: str | None
    filed_date: date | None
    text: str
    content_hash: bytes
    parser_version: str
    strategies: list[str]


@dataclass(frozen=True)
class Existing:
    id: UUID
    content_hash: bytes
    parser_version: str
    strategies: frozenset[str]

    def same_as(self, row: "DocumentRow") -> bool:
        return (
            self.content_hash == row.content_hash
            and self.parser_version == row.parser_version
            and self.strategies == frozenset(row.strategies)
        )


@dataclass(frozen=True)
class StoredTable:
    ordinal: int  # table index in the document
    table: ParsedTable
    section_key: str | None
    char_start: int
    char_end: int


def _cell(c: Cell) -> list[str | None]:
    return [c.raw, str(c.value) if c.value is not None else None]


def _grid(t: ParsedTable) -> str:
    return json.dumps(
        {
            "header": t.header,
            "rows": [{"label": r.label, "cells": [_cell(c) for c in r.cells]} for r in t.rows],
        }
    )


def _vec(v: Sequence[float]) -> str:
    return "[" + ",".join(f"{x:.7g}" for x in v) + "]"


async def existing_document(s: AsyncSession, row: DocumentRow) -> Existing | None:
    stmt, key = (
        (FIND_BY_FILING, row.filing_accession)
        if row.filing_accession
        else (FIND_BY_NOTE, row.note_id)
    )
    found = (await s.execute(stmt, {"k": key})).first()
    if found is None:
        return None
    return Existing(
        UUID(str(found.id)),
        bytes(found.content_hash),
        found.parser_version,
        frozenset(found.strategies),
    )


async def write_document(
    sm: async_sessionmaker[AsyncSession],
    row: DocumentRow,
    sections: Sequence[Section],
    tables: Sequence[StoredTable],
    chunks: Sequence[ChunkDraft],
    vectors: Sequence[Sequence[float]],
) -> UUID:
    if len(chunks) != len(vectors):
        raise ValueError("one vector per chunk required")
    async with tenant_session(sm, tenant_id=row.tenant_id, user_id=None) as s:
        prev = await existing_document(s, row)
        if prev and prev.same_as(row):
            return prev.id
        if prev:
            await s.execute(text("delete from documents where id = :i"), {"i": prev.id})
        doc_id = UUID(str((await s.execute(INSERT_DOCUMENT, asdict(row))).scalar_one()))
        if sections:
            await s.execute(INSERT_SECTION, [{"d": doc_id} | asdict(sec) for sec in sections])
        table_ids: dict[int, UUID] = {}
        for t in tables:
            new_id = (
                await s.execute(
                    INSERT_TABLE,
                    {
                        "d": doc_id,
                        "sk": t.section_key,
                        "o": t.ordinal,
                        "c": t.table.caption,
                        "sc": t.table.scale,
                        "u": t.table.unit,
                        "g": _grid(t.table),
                        "tr": render_table(t.table),
                        "cs": t.char_start,
                        "ce": t.char_end,
                    },
                )
            ).scalar_one()
            table_ids[t.ordinal] = UUID(str(new_id))
        await _insert_chunks(s, doc_id, row, chunks, vectors, table_ids)
    return doc_id


async def _insert_chunks(
    s: AsyncSession,
    doc_id: UUID,
    row: DocumentRow,
    chunks: Sequence[ChunkDraft],
    vectors: Sequence[Sequence[float]],
    table_ids: dict[int, UUID],
) -> None:
    params = [
        {
            "d": doc_id,
            "t": row.tenant_id,
            "st": c.strategy,
            "o": c.ordinal,
            "k": c.kind,
            "tx": c.text,
            "et": c.embed_text,
            "cs": c.char_start,
            "ce": c.char_end,
            "sk": c.section_key,
            "tid": table_ids.get(c.table_ordinal) if c.table_ordinal is not None else None,
            "cik": row.company_cik,
            "f": row.form,
            "fy": row.fiscal_year,
            "fp": row.fiscal_period,
            "fd": row.filed_date,
            "src": row.source_kind,
            "e": _vec(v),
        }
        for c, v in zip(chunks, vectors, strict=True)
    ]
    for i in range(0, len(params), CHUNK_BATCH):
        await s.execute(INSERT_CHUNK, params[i : i + CHUNK_BATCH])
