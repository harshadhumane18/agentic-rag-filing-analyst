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
from filing_analyst.sec.submissions import (
    company_profile,
    companyfacts_url,
    document_url,
    fiscal_year_offset,
    list_filings,
)
from filing_analyst.xbrl.facts import parse_companyfacts, upsert_facts

__all__ = ["PARSER_VERSION", "Deps", "embed_unique", "ingest_company", "ingest_filing", "load_xbrl"]

ALL_STRATEGIES = ("fixed", "section", "section_tables")

UPSERT_COMPANY = text(
    "insert into companies (cik, ticker, name, sector, fiscal_year_end, fiscal_year_offset) "
    "values (:cik, :ticker, :name, :sector, :fye, :offset) on conflict (cik) do update set "
    "ticker = excluded.ticker, name = excluded.name, sector = excluded.sector, "
    "fiscal_year_end = excluded.fiscal_year_end, fiscal_year_offset = excluded.fiscal_year_offset"
)
COMPANY_ROW = text(
    "select ticker::text, cik, name, sector, fiscal_year_end, fiscal_year_offset "
    "from companies where cik = :cik"
)
DROP_STALE_TICKER = text(
    "delete from companies c where c.ticker = :ticker and c.cik <> :cik "
    "and not exists (select 1 from filings f where f.cik = c.cik) "
    "and not exists (select 1 from xbrl_facts x where x.cik = c.cik) "
    "and not exists (select 1 from notes n where n.company_cik = c.cik)"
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
    strategies: tuple[str, ...] = ALL_STRATEGIES  # default when a job doesn't specify


async def _company(deps: Deps, cik: str, payload: dict[str, Any] | None = None) -> Company:
    """The manifest company; else one added by approval: resolved from SEC on its first job
    (`new_company` in the payload), then read back from the companies table."""
    known = next((c for c in deps.corpus.companies if c.cik == cik), None)
    if known is not None:
        return known
    if payload and payload.get("new_company"):
        name, fye = await company_profile(deps.edgar, cik)
        offset = fiscal_year_offset(await deps.edgar.get_json(companyfacts_url(cik)), fye)
        return Company(
            ticker=str(payload["new_company"]["ticker"]).upper(),
            cik=cik,
            name=name,
            sector="other",
            fiscal_year_end=fye,
            fiscal_year_offset=offset,
        )
    async with tenant_session(deps.sm, tenant_id=None, user_id=None) as s:
        row = (await s.execute(COMPANY_ROW, {"cik": cik})).first()
    if row is None:
        raise ValueError(f"company {cik} is neither in the manifest nor ingested")
    return Company(
        ticker=row.ticker,
        cik=row.cik,
        name=row.name,
        sector=row.sector,
        fiscal_year_end=row.fiscal_year_end,
        fiscal_year_offset=row.fiscal_year_offset,
    )


def _strategies(deps: Deps, payload: dict[str, Any]) -> list[str]:
    chosen = payload.get("strategies") or list(deps.strategies)
    return [s for s in ALL_STRATEGIES if s in chosen]


async def _upsert_company(s: AsyncSession, c: Company) -> None:
    # A ticker can move to a new filer (XOM → a new holdco CIK). Drop the stale row if nothing
    # references it yet, so the unique ticker can follow the manifest.
    await s.execute(DROP_STALE_TICKER, {"ticker": c.ticker, "cik": c.cik})
    await s.execute(
        UPSERT_COMPANY,
        {
            "cik": c.cik,
            "ticker": c.ticker,
            "name": c.name,
            "sector": c.sector,
            "fye": c.fiscal_year_end,
            "offset": c.fiscal_year_offset,
        },
    )


async def embed_unique(embedder: Embedder, texts: list[str]) -> list[list[float]]:
    """Embed each distinct text once (strategies share many identical chunks), off the loop."""
    unique = list(dict.fromkeys(texts))
    vecs = await asyncio.to_thread(embedder.embed_documents, unique)
    by_text = dict(zip(unique, vecs, strict=True))
    return [by_text[t] for t in texts]


async def ingest_company(deps: Deps, ctx: JobContext) -> None:
    company = await _company(deps, ctx.payload["cik"], ctx.payload)
    years = set(ctx.payload.get("fiscal_years") or deps.corpus.fiscal_years)
    strategies = _strategies(deps, ctx.payload)
    tag = "+".join(strategies)
    async with tenant_session(deps.sm, tenant_id=None, user_id=None) as s:
        await _upsert_company(s, company)
    refs = await list_filings(deps.edgar, company.cik, deps.corpus.forms)
    queued, annual_years = 0, set()
    for r in refs:
        fy, _ = filing_fiscal(
            None, r.report_date, r.form, company.fiscal_year_end, company.fiscal_year_offset
        )
        if fy not in years:
            continue
        if r.form.startswith("10-K"):
            annual_years.add(fy)
        await enqueue(
            deps.sm,
            kind="ingest_filing",
            idempotency_key=f"filing:{r.accession}:{PARSER_VERSION}:{tag}",
            payload={
                "cik": company.cik,
                "accession": r.accession,
                "form": r.form,
                "filing_date": r.filing_date.isoformat(),
                "report_date": r.report_date.isoformat(),
                "primary_document": r.primary_document,
                "is_amendment": r.is_amendment,
                "strategies": strategies,
            },
        )
        queued += 1
    await enqueue(
        deps.sm,
        kind="load_xbrl",
        payload={"cik": company.cik},
        idempotency_key=f"xbrl:{company.cik}:{PARSER_VERSION}:{date.today().isoformat()}",
    )
    await ctx.progress({"filings_enqueued": queued})
    if missing := sorted(years - annual_years):
        # Fail loudly (after enqueuing what exists): a silent gap corrupts the corpus.
        raise ValueError(
            f"{company.ticker} ({company.cik}): missing 10-K for fiscal years {missing}"
        )


async def ingest_filing(deps: Deps, ctx: JobContext) -> None:
    p: dict[str, Any] = ctx.payload
    company = await _company(deps, p["cik"], p)
    strategies = _strategies(deps, p)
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
            content_hash,
            PARSER_VERSION,
            strategies,
        )
        prev = await existing_document(s, probe)
    if prev and prev.same_as(probe):
        await ctx.progress({"stage": "unchanged"})
        return  # idempotent fast path: no parsing, no embedding

    await ctx.progress({"stage": "parsing"})
    doc = await asyncio.to_thread(normalize_html, raw)
    fy, fp = filing_fiscal(
        doc.dei.get("DocumentFiscalPeriodFocus"),
        date.fromisoformat(p["report_date"]),
        p["form"],
        company.fiscal_year_end,
        company.fiscal_year_offset,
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
    chunks = [c for c in chunk_document(doc, sections, tables, meta) if c.strategy in strategies]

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
        strategies,
    )
    await write_document(deps.sm, row, sections, stored, chunks, vectors)
    await ctx.progress({"stage": "done", "chunks": len(chunks), "sections": len(sections)})


async def load_xbrl(deps: Deps, ctx: JobContext) -> None:
    company = await _company(deps, ctx.payload["cik"], ctx.payload)
    async with tenant_session(deps.sm, tenant_id=None, user_id=None) as s:
        await _upsert_company(s, company)
    body = await deps.edgar.get_json(companyfacts_url(company.cik))
    parsed = parse_companyfacts(body, company)
    inserted = await upsert_facts(deps.sm, parsed.rows)
    await ctx.progress({"facts": len(parsed.rows), "inserted": inserted, "skipped": parsed.skipped})
