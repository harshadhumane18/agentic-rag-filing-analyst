from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
import pytest
import respx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

import filing_analyst.ingest.pipeline as pipeline
import filing_analyst.ingest.store as store
from filing_analyst.db.tenant import tenant_session
from filing_analyst.ingest.pipeline import Deps, ingest_company, ingest_filing, load_xbrl
from filing_analyst.jobs.worker import JobContext
from filing_analyst.sec.submissions import companyfacts_url, document_url, submissions_url
from tests.embedders import HashEmbedder
from tests.fixtures_util import SEC, filing_html, filing_index, load_json

SM = async_sessionmaker[AsyncSession]
CONFIG = Path(__file__).resolve().parents[2] / "config"
AAPL_10K = next(r for r in filing_index() if r["file"].startswith("aapl_10k"))


def ctx(kind: str, payload: dict[str, Any]) -> JobContext:
    async def progress(p: dict[str, Any]) -> None:
        return None

    return JobContext(uuid4(), kind, payload, None, None, 1, progress)


def filing_payload(row: dict[str, str]) -> dict[str, Any]:
    return {
        k: row[k]
        for k in ("cik", "accession", "form", "filing_date", "report_date", "primary_document")
    } | {"is_amendment": False}


def mock_document(row: dict[str, str]) -> None:
    respx.get(document_url(row["cik"], row["accession"], row["primary_document"])).mock(
        return_value=httpx.Response(200, content=filing_html(row["file"].split("_2")[0]))
    )


async def q(sm: SM, sql: str) -> Any:
    async with tenant_session(sm, tenant_id=None, user_id=None) as s:
        return (await s.execute(text(sql))).all()


@respx.mock
async def test_ingest_filing_writes_doc_sections_tables_and_3_strategies(
    deps: Deps, worker_sessionmaker: SM
) -> None:
    mock_document(AAPL_10K)
    await ingest_filing(deps, ctx("ingest_filing", filing_payload(AAPL_10K)))
    (doc,) = await q(
        worker_sessionmaker,
        "select id, company_cik, fiscal_year, fiscal_period, form from documents",
    )
    assert (doc.company_cik, doc.fiscal_year, doc.fiscal_period, doc.form) == (
        "0000320193",
        2024,
        "FY",
        "10-K",
    )
    assert len(await q(worker_sessionmaker, "select 1 from sections")) >= 15
    assert await q(
        worker_sessionmaker,
        "select 1 from filing_tables where text_rendering like '%Total net sales%' limit 1",
    )
    rows = await q(
        worker_sessionmaker,
        "select strategy, count(*) n, min(vector_dims(embedding)) d, "
        "bool_and(company_cik = '0000320193' and fiscal_year = 2024) meta from chunks group by strategy",
    )
    assert {r.strategy for r in rows} == {"fixed", "section", "section_tables"}
    assert all(r.d == 384 and r.meta and r.n > 50 for r in rows)
    (filing,) = await q(
        worker_sessionmaker, "select fiscal_year, fiscal_period, parser_version from filings"
    )
    assert tuple(filing) == (2024, "FY", pipeline.PARSER_VERSION)


@respx.mock
async def test_reingest_same_filing_is_noop(deps: Deps, worker_sessionmaker: SM) -> None:
    mock_document(AAPL_10K)
    await ingest_filing(deps, ctx("ingest_filing", filing_payload(AAPL_10K)))
    before = await q(worker_sessionmaker, "select id from chunks order by id")
    await ingest_filing(deps, ctx("ingest_filing", filing_payload(AAPL_10K)))
    assert await q(worker_sessionmaker, "select id from chunks order by id") == before


@respx.mock
async def test_parser_version_bump_replaces_document(
    deps: Deps, worker_sessionmaker: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    mock_document(AAPL_10K)
    await ingest_filing(deps, ctx("ingest_filing", filing_payload(AAPL_10K)))
    (old,) = await q(worker_sessionmaker, "select id from documents")
    monkeypatch.setattr(pipeline, "PARSER_VERSION", "test-2")
    await ingest_filing(deps, ctx("ingest_filing", filing_payload(AAPL_10K)))
    (new,) = await q(worker_sessionmaker, "select id, parser_version from documents")
    assert new.id != old.id and new.parser_version == "test-2"


@respx.mock
async def test_rerun_after_crash_is_idempotent(
    deps: Deps, worker_sessionmaker: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    mock_document(AAPL_10K)
    real = store._insert_chunks

    async def crash(*a: Any, **k: Any) -> None:
        raise RuntimeError("worker killed mid-write")

    monkeypatch.setattr(store, "_insert_chunks", crash)
    with pytest.raises(RuntimeError):
        await ingest_filing(deps, ctx("ingest_filing", filing_payload(AAPL_10K)))
    assert await q(worker_sessionmaker, "select 1 from documents") == []
    assert await q(worker_sessionmaker, "select 1 from chunks") == []
    monkeypatch.setattr(store, "_insert_chunks", real)
    await ingest_filing(deps, ctx("ingest_filing", filing_payload(AAPL_10K)))
    assert len(await q(worker_sessionmaker, "select 1 from documents")) == 1
    dupes = await q(
        worker_sessionmaker,
        "select strategy, ordinal from chunks group by 1, 2 having count(*) > 1",
    )
    assert dupes == []


@respx.mock
async def test_ingest_company_enqueues_in_scope_filings_only(
    deps: Deps, worker_sessionmaker: SM
) -> None:
    sub = load_json("submissions_aapl.json")
    respx.get(submissions_url("0000320193")).mock(return_value=httpx.Response(200, json=sub))
    for page in sub["filings"].get("files", []):
        respx.get(f"https://data.sec.gov/submissions/{page['name']}").mock(
            return_value=httpx.Response(200, content=(SEC / page["name"]).read_bytes())
        )
    await ingest_company(deps, ctx("ingest_company", {"cik": "0000320193"}))
    jobs = await q(worker_sessionmaker, "select kind, payload from jobs")
    filings = [j.payload for j in jobs if j.kind == "ingest_filing"]
    assert filings and {j.kind for j in jobs} == {"ingest_filing", "load_xbrl"}
    assert all(p["form"] in {"10-K", "10-Q", "10-K/A", "10-Q/A"} for p in filings)
    assert all("2021-09-01" < p["report_date"] < "2024-10-15" for p in filings)
    assert sum(p["form"] == "10-K" for p in filings) == 3
    await ingest_company(deps, ctx("ingest_company", {"cik": "0000320193"}))
    assert len(await q(worker_sessionmaker, "select 1 from jobs")) == len(
        jobs
    )  # idempotent fan-out


@respx.mock
async def test_load_xbrl_idempotent(deps: Deps, worker_sessionmaker: SM) -> None:
    respx.get(companyfacts_url("0000320193")).mock(
        return_value=httpx.Response(200, json=load_json("companyfacts_aapl.json"))
    )
    await load_xbrl(deps, ctx("load_xbrl", {"cik": "0000320193"}))
    n = len(await q(worker_sessionmaker, "select 1 from xbrl_facts"))
    await load_xbrl(deps, ctx("load_xbrl", {"cik": "0000320193"}))
    assert n > 1000 and len(await q(worker_sessionmaker, "select 1 from xbrl_facts")) == n


class CountingEmbedder(HashEmbedder):
    def __init__(self) -> None:
        super().__init__()
        self.seen: list[str] = []

    def embed_documents(self, texts):  # type: ignore[no-untyped-def]
        self.seen += list(texts)
        return super().embed_documents(texts)


@respx.mock
async def test_identical_chunk_texts_are_embedded_once(deps: Deps, worker_sessionmaker: SM) -> None:
    mock_document(AAPL_10K)
    counting = CountingEmbedder()
    await ingest_filing(
        Deps(deps.sm, deps.edgar, counting, deps.corpus, deps.concepts),
        ctx("ingest_filing", filing_payload(AAPL_10K)),
    )
    assert len(counting.seen) == len(set(counting.seen))
    (n,) = await q(worker_sessionmaker, "select count(*) from chunks")
    assert n[0] > len(counting.seen)  # some chunks share an embedding


@respx.mock
async def test_configured_strategies_only(deps: Deps, worker_sessionmaker: SM) -> None:
    mock_document(AAPL_10K)
    only = Deps(
        deps.sm,
        deps.edgar,
        deps.embedder,
        deps.corpus,
        deps.concepts,
        strategies=("section_tables",),
    )
    await ingest_filing(only, ctx("ingest_filing", filing_payload(AAPL_10K)))
    rows = await q(worker_sessionmaker, "select distinct strategy from chunks")
    assert [r.strategy for r in rows] == ["section_tables"]


@respx.mock
async def test_ingest_company_scope_uses_offset_and_flags_missing_10k(
    deps: Deps, worker_sessionmaker: SM
) -> None:
    from filing_analyst.corpus.manifest import Company, Corpus
    from tests.unit.sec.test_submissions import submissions

    hd = Company(
        ticker="HD",
        cik="0000354950",
        name="Home Depot",
        sector="retail",
        fiscal_year_end="0131",
        fiscal_year_offset=-1,
    )
    respx.get(submissions_url(hd.cik)).mock(
        return_value=httpx.Response(
            200,
            json=submissions(
                [
                    ("k21", "10-K", "2022-03-23", "2022-01-30", "k21.htm"),
                    ("k22", "10-K", "2023-03-15", "2023-01-29", "k22.htm"),
                    ("k23", "10-K", "2024-03-13", "2024-01-28", "k23.htm"),
                    ("k24", "10-K", "2025-03-21", "2025-02-02", "k24.htm"),
                ],
                [],
            ),
        )
    )
    d = Deps(deps.sm, deps.edgar, deps.embedder, Corpus(companies=[hd]), deps.concepts)
    await ingest_company(d, ctx("ingest_company", {"cik": hd.cik}))
    accs = sorted(
        j.payload["accession"]
        for j in await q(worker_sessionmaker, "select payload from jobs where kind='ingest_filing'")
    )
    assert accs == ["k22", "k23", "k24"]

    gap = hd.model_copy(update={"ticker": "LOW", "cik": "0000060667"})
    respx.get(submissions_url(gap.cik)).mock(
        return_value=httpx.Response(
            200, json=submissions([("g23", "10-K", "2024-03-13", "2024-01-28", "g23.htm")], [])
        )
    )
    d2 = Deps(deps.sm, deps.edgar, deps.embedder, Corpus(companies=[gap]), deps.concepts)
    with pytest.raises(ValueError, match="missing 10-K"):
        await ingest_company(
            d2, ctx("ingest_company", {"cik": gap.cik, "fiscal_years": [2022, 2023]})
        )


async def test_company_upsert_handles_ticker_moving_to_new_cik(
    deps: Deps, worker_sessionmaker: SM
) -> None:
    from filing_analyst.corpus.manifest import Company
    from filing_analyst.db.tenant import tenant_session
    from filing_analyst.ingest.pipeline import _upsert_company

    old = Company(
        ticker="XOM",
        cik="0002115436",
        name="ExxonMobil Holdings",
        sector="energy",
        fiscal_year_end="1231",
    )
    new = old.model_copy(update={"cik": "0000034088", "name": "EXXON MOBIL CORP"})
    async with tenant_session(worker_sessionmaker, tenant_id=None, user_id=None) as s:
        await _upsert_company(s, old)
    async with tenant_session(worker_sessionmaker, tenant_id=None, user_id=None) as s:
        await _upsert_company(s, new)
    assert [
        tuple(r)
        for r in await q(
            worker_sessionmaker, "select cik, ticker from companies where ticker='XOM'"
        )
    ] == [("0000034088", "XOM")]


@respx.mock
async def test_ingest_company_not_in_manifest_resolves_from_sec(
    deps: Deps, worker_sessionmaker: SM
) -> None:
    from dataclasses import replace

    from filing_analyst.corpus.manifest import Corpus

    others = [c for c in deps.corpus.companies if c.ticker != "AAPL"]
    no_aapl = replace(
        deps, corpus=Corpus.model_validate({**deps.corpus.model_dump(), "companies": others})
    )
    sub = load_json("submissions_aapl.json")
    respx.get(submissions_url("0000320193")).mock(return_value=httpx.Response(200, json=sub))
    for page in sub["filings"].get("files", []):
        respx.get(f"https://data.sec.gov/submissions/{page['name']}").mock(
            return_value=httpx.Response(200, content=(SEC / page["name"]).read_bytes())
        )
    respx.get(companyfacts_url("0000320193")).mock(
        return_value=httpx.Response(200, json=load_json("companyfacts_aapl.json"))
    )
    payload = {"cik": "0000320193", "new_company": {"ticker": "AAPL", "name": "Apple Inc."}}
    await ingest_company(no_aapl, ctx("ingest_company", payload))
    (row,) = await q(
        worker_sessionmaker,
        "select ticker::text, sector, fiscal_year_end, fiscal_year_offset from companies",
    )
    assert (row.ticker, row.sector, row.fiscal_year_end, row.fiscal_year_offset) == (
        "AAPL",
        "other",
        "0926",
        0,
    )
    jobs = await q(worker_sessionmaker, "select kind from jobs")
    assert sum(j.kind == "ingest_filing" for j in jobs) > 3
