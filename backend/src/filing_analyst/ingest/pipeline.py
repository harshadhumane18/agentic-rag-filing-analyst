"""Job handlers: ingest_company → ingest_filing (per accession) + load_xbrl (per company)."""

import asyncio
import hashlib
from dataclasses import dataclass
from datetime import date
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from filing_analyst.corpus.manifest import Company, ConceptMap, Corpus
from filing_analyst.db.tenant import tenant_session
from filing_analyst.fiscal import filing_fiscal
from filing_analyst.ingest.chunking import DocMeta, chunk_document
from filing_analyst.ingest.embed import Embedder
from filing_analyst.ingest.html import normalize_html
from filing_analyst.ingest.sections import detect_sections
from filing_analyst.ingest.store import DocumentRow, StoredTable, existing_document, write_document
from filing_analyst.ingest.tables import extract_table
from filing_analyst.ingest.version import PARSER_VERSION
from filing_analyst.jobs.queue import enqueue
from filing_analyst.jobs.worker import JobContext
from filing_analyst.sec.client import EdgarClient
from filing_analyst.sec.submissions import companyfacts_url, document_url, list_filings
from filing_analyst.xbrl.facts import parse_companyfacts, upsert_facts

__all__ = ["PARSER_VERSION", "Deps", "ingest_company", "ingest_filing", "load_xbrl"]

UPSERT_COMPANY = text(
    "insert into companies (cik, ticker, name, sector, fiscal_year_end) "
    "values (:cik, :ticker, :name, :sector, :fye) on conflict (cik) do update set "
    "ticker = excluded.ticker, name = excluded.name, sector = excluded.sector, "
    "fiscal_year_end = excluded.fiscal_year_end"
)
UPSERT_FILING = text(
    "insert into filings (accession, cik, form, filing_date, report_date, fiscal_year, "
    "fiscal_period, primary_document, is_amendment, source_url, content_hash, parser_version) "
    "values (:a, :c, :f, :fd, :rd, :fy, :fp, :pd, :am, :u, :h, :v) on conflict (accession) "
    "do update set fiscal_year = excluded.fiscal_year, fiscal_period = excluded.fiscal_period, "
    "content_hash = excluded.content_hash, parser_version = excluded.parser_version, "
    "ingested_at = now()"
)


@dataclass(frozen=True)
class Deps:
    sm: async_sessionmaker[AsyncSession]  # fa_worker
    edgar: EdgarClient
    embedder: Embedder
    corpus: Corpus
    concepts: ConceptMap
    strategies: tuple[str, ...] = ("fixed", "section", "section_tables")


def _company(deps: Deps, cik: str) -> Company:
    return next(c for c in deps.corpus.companies if c.cik == cik)


async def _upsert_company(s: AsyncSession, c: Company) -> None:
    await s.execute(
        UPSERT_COMPANY,
        {
            "cik": c.cik,
            "ticker": c.ticker,
            "name": c.name,
            "sector": c.sector,
            "fye": c.fiscal_year_end,
        },
    )


async def embed_unique(embedder: Embedder, texts: list[str]) -> list[list[float]]:
    """Embed each distinct text once (strategies share many identical chunks), off the loop."""
    unique = list(dict.fromkeys(texts))
    vecs = await asyncio.to_thread(embedder.embed_documents, unique)
    by_text = dict(zip(unique, vecs, strict=True))
    return [by_text[t] for t in texts]


async def ingest_company(deps: Deps, ctx: JobContext) -> None:
    company = _company(deps, ctx.payload["cik"])
    years = set(ctx.payload.get("fiscal_years") or deps.corpus.fiscal_years)
    async with tenant_session(deps.sm, tenant_id=None, user_id=None) as s:
        await _upsert_company(s, company)
    refs = await list_filings(deps.edgar, company.cik, deps.corpus.forms)
    queued = 0
    for r in refs:
        fy, _ = filing_fiscal(None, None, r.report_date, r.form, company.fiscal_year_end)
        if fy not in years:
            continue
        await enqueue(
            deps.sm,
            kind="ingest_filing",
            idempotency_key=f"filing:{r.accession}:{PARSER_VERSION}",
            payload={
                "cik": company.cik,
                "accession": r.accession,
                "form": r.form,
                "filing_date": r.filing_date.isoformat(),
                "report_date": r.report_date.isoformat(),
                "primary_document": r.primary_document,
                "is_amendment": r.is_amendment,
            },
        )
        queued += 1
    await enqueue(
        deps.sm,
        kind="load_xbrl",
        payload={"cik": company.cik},
        idempotency_key=f"xbrl:{company.cik}:{date.today().isoformat()}",
    )
    await ctx.progress({"filings_enqueued": queued})


async def ingest_filing(deps: Deps, ctx: JobContext) -> None:
    p: dict[str, Any] = ctx.payload
    company = _company(deps, p["cik"])
    url = document_url(company.cik, p["accession"], p["primary_document"])
    raw = await deps.edgar.get_bytes(url)
    content_hash = hashlib.sha256(raw).digest()

    async with tenant_session(deps.sm, tenant_id=None, user_id=None) as s:
        probe = DocumentRow(
            "filing",
            None,
            p["accession"],
            None,
            "",
            None,
            None,
            None,
            None,
            None,
            "",
            b"",
            PARSER_VERSION,
        )
        prev = await existing_document(s, probe)
    if prev and prev[1] == content_hash and prev[2] == PARSER_VERSION:
        await ctx.progress({"stage": "unchanged"})
        return  # idempotent fast path: no parsing, no embedding

    await ctx.progress({"stage": "parsing"})
    doc = await asyncio.to_thread(normalize_html, raw)
    dei_fy = doc.dei.get("DocumentFiscalYearFocus", "")
    fy, fp = filing_fiscal(
        int(dei_fy) if dei_fy.isdigit() else None,
        doc.dei.get("DocumentFiscalPeriodFocus"),
        date.fromisoformat(p["report_date"]),
        p["form"],
        company.fiscal_year_end,
    )
    sections = detect_sections(doc, p["form"])
    tables, stored = [], []
    for b in doc.blocks:
        if b.kind != "table" or b.table_index is None:
            continue
        t = extract_table(
            doc.tables[b.table_index], doc.text[max(0, b.char_start - 300) : b.char_start]
        )
        tables.append(t)
        key = next((s.key for s in sections if s.char_start <= b.char_start < s.char_end), None)
        if t.rows:
            stored.append(StoredTable(b.table_index, t, key, b.char_start, b.char_end))
    meta = DocMeta(company.ticker, p["form"], fy, fp, f"{company.ticker} {p['form']} FY{fy} {fp}")
    chunks = [
        c for c in chunk_document(doc, sections, tables, meta) if c.strategy in deps.strategies
    ]

    await ctx.progress({"stage": "embedding", "chunks": len(chunks)})
    vectors = await embed_unique(deps.embedder, [c.embed_text for c in chunks])

    await ctx.progress({"stage": "writing"})
    async with tenant_session(deps.sm, tenant_id=None, user_id=None) as s:
        await _upsert_company(s, company)
        await s.execute(
            UPSERT_FILING,
            {
                "a": p["accession"],
                "c": company.cik,
                "f": p["form"],
                "fd": date.fromisoformat(p["filing_date"]),
                "rd": date.fromisoformat(p["report_date"]),
                "fy": fy,
                "fp": fp,
                "pd": p["primary_document"],
                "am": bool(p.get("is_amendment")),
                "u": url,
                "h": content_hash,
                "v": PARSER_VERSION,
            },
        )
    row = DocumentRow(
        "filing",
        None,
        p["accession"],
        None,
        meta.title,
        company.cik,
        fy,
        fp,
        p["form"],
        date.fromisoformat(p["filing_date"]),
        doc.text,
        content_hash,
        PARSER_VERSION,
    )
    await write_document(deps.sm, row, sections, stored, chunks, vectors)
    await ctx.progress({"stage": "done", "chunks": len(chunks), "sections": len(sections)})


async def load_xbrl(deps: Deps, ctx: JobContext) -> None:
    company = _company(deps, ctx.payload["cik"])
    async with tenant_session(deps.sm, tenant_id=None, user_id=None) as s:
        await _upsert_company(s, company)
    body = await deps.edgar.get_json(companyfacts_url(company.cik))
    parsed = parse_companyfacts(body, company)
    inserted = await upsert_facts(deps.sm, parsed.rows)
    await ctx.progress({"facts": len(parsed.rows), "inserted": inserted, "skipped": parsed.skipped})
