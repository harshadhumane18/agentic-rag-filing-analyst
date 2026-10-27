import json
import re
from typing import Any
from uuid import UUID, uuid4

import pytest
import respx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from filing_analyst.auth.principal import Principal, Role
from filing_analyst.db.tenant import tenant_session
from filing_analyst.evals.golden import AbstainExpected, NumericExpected, Question, SectionLocator
from filing_analyst.evals.locate import gold_chunk_ids
from filing_analyst.evals.naive import NaivePipeline, NaiveRetriever
from filing_analyst.ingest.pipeline import Deps, ingest_filing
from filing_analyst.llm.types import ChatResponse, DataClass
from tests.corpus_helpers import add_chunk, add_document
from tests.embedders import HashEmbedder
from tests.factories import TenantWorld
from tests.integration.test_ingest_pipeline import AAPL_10K, ctx, filing_payload, mock_document

SM = async_sessionmaker[AsyncSession]


class FakeLlm:
    def __init__(self, content: str) -> None:
        self.content, self.calls = content, []

    async def chat(self, req: Any, **kw: Any) -> ChatResponse:
        self.calls.append((req, kw))
        return ChatResponse(
            content=self.content,
            tool_calls=[],
            finish_reason="stop",
            usage=None,
            provider="fake",
            model="m",
            latency_ms=1,
        )


@pytest.fixture
async def mini_corpus(deps: Deps) -> None:
    with respx.mock:
        mock_document(AAPL_10K)
        await ingest_filing(deps, ctx("ingest_filing", filing_payload(AAPL_10K)))


Q = Question.model_validate(
    {
        "id": "lookup-001",
        "type": "lookup",
        "question": "What were Apple's total net sales in 2024?",
        "tickers": ["AAPL"],
        "expected": NumericExpected(value=391035000000, unit="USD"),
    }
)


def principal(w: TenantWorld) -> Principal:
    return Principal(w.admin_id, w.tenant_id, Role.ANALYST, "session")


async def test_citations_map_to_real_chunks(mini_corpus: None, app_sessionmaker: SM) -> None:
    llm = FakeLlm(
        json.dumps(
            {
                "answer": "Total net sales were $391.0 billion.",
                "abstain": False,
                "claims": [
                    {
                        "text": "Total net sales were $391.0 billion",
                        "kind": "numeric",
                        "citations": [1, 2, 99],
                    }
                ],
            }
        )
    )
    p = NaivePipeline(
        NaiveRetriever(app_sessionmaker, HashEmbedder(), k=8), llm, lambda q: DataClass.PUBLIC
    )  # type: ignore[arg-type]
    out = await p.answer(Q, None)
    assert len(out.retrieved) == 8 and out.llm_calls == 1
    cites = out.answer.claims[0].citations
    assert [c.chunk_id for c in cites] == [
        out.retrieved[0].ref.chunk_id,
        out.retrieved[1].ref.chunk_id,
    ]  # type: ignore[union-attr]
    req, kw = llm.calls[0]
    assert kw["role"] == "reasoning" and kw["data_class"] == DataClass.PUBLIC
    assert "[1]" in req.messages[-1].content


async def test_unparseable_output_abstains(mini_corpus: None, app_sessionmaker: SM) -> None:
    p = NaivePipeline(
        NaiveRetriever(app_sessionmaker, HashEmbedder()),
        FakeLlm("not json"),
        lambda q: DataClass.PUBLIC,
    )  # type: ignore[arg-type]
    out = await p.answer(Q, None)
    assert out.answer.abstained and out.answer.abstain_reason == "unparseable"


async def test_team_b_never_retrieves_team_a_notes(
    worker_sessionmaker: SM, app_sessionmaker: SM, two_tenants: tuple[TenantWorld, TenantWorld]
) -> None:
    a, b = two_tenants
    emb = HashEmbedder()
    vec = "[" + ",".join(str(x) for x in emb.embed_query("secret margin thesis")) + "]"
    async with tenant_session(worker_sessionmaker, tenant_id=a.tenant_id, user_id=None) as s:
        note = await add_chunk(
            s,
            await add_document(s, tenant_id=a.tenant_id, kind="team_note"),
            tenant_id=a.tenant_id,
            embedding=vec,
            source_kind="team_note",
        )
    r = NaiveRetriever(app_sessionmaker, emb, strategy="section")
    seen_a = {c.ref.chunk_id for c in await r.search("secret margin thesis", principal(a))}
    seen_b = {c.ref.chunk_id for c in await r.search("secret margin thesis", principal(b))}
    assert note in seen_a and note not in seen_b


async def test_gold_chunks_for_section_quote(mini_corpus: None, worker_sessionmaker: SM) -> None:
    async with tenant_session(worker_sessionmaker, tenant_id=None, user_id=None) as s:
        body = (
            await s.execute(
                text(
                    "select c.text from chunks c join documents d on d.id = c.document_id "
                    "where c.section_key = '1A' and c.strategy = 'section' order by c.ordinal "
                    "offset 3 limit 1"
                )
            )
        ).scalar_one()
    quote = re.sub(r"\s+", " ", body)[200:320]
    q = Question.model_validate(
        {
            "id": "narrative-001",
            "type": "narrative",
            "question": "What risks?",
            "expected": AbstainExpected(reason="advice"),
            "evidence": [
                SectionLocator(accession=AAPL_10K["accession"], section_key="1A", quote=quote)
            ],
        }
    )
    gold = await gold_chunk_ids(worker_sessionmaker, q, "section", None)
    assert gold
    async with tenant_session(worker_sessionmaker, tenant_id=None, user_id=None) as s:
        texts = (
            (
                await s.execute(
                    text("select text from chunks where id = any(:ids)"), {"ids": list(gold)}
                )
            )
            .scalars()
            .all()
        )
    assert all(quote in re.sub(r"\s+", " ", t) for t in texts)
    whole = await gold_chunk_ids(
        worker_sessionmaker,
        q.model_copy(
            update={"evidence": [SectionLocator(accession=AAPL_10K["accession"], section_key="1A")]}
        ),
        "section",
        None,
    )
    assert gold < whole and len(whole) > 10
    assert isinstance(next(iter(gold)), UUID)
    _ = uuid4


async def test_gold_chunks_for_facts_use_ingested_filings_and_per_share_scale(
    mini_corpus: None, worker_sessionmaker: SM
) -> None:
    from filing_analyst.evals.golden import FactLocator
    from filing_analyst.xbrl.facts import parse_companyfacts, upsert_facts
    from tests.fixtures_util import load_json
    from tests.unit.test_review_fixes_fiscal import AAPL

    rows = parse_companyfacts(load_json("companyfacts_aapl.json"), AAPL).rows
    await upsert_facts(worker_sessionmaker, rows)
    revenue = "RevenueFromContractWithCustomerExcludingAssessedTax"
    async with tenant_session(worker_sessionmaker, tenant_id=None, user_id=None) as s:
        # A later 10-K (outside the corpus) re-reports FY2024 revenue as a comparative.
        await s.execute(
            text(
                "insert into xbrl_facts (cik, taxonomy, concept, unit, value, period_start, "
                "period_end, duration_days, fiscal_year, fiscal_period, form, accession, filed) "
                "select cik, taxonomy, concept, unit, value, period_start, period_end, "
                "duration_days, fiscal_year, fiscal_period, form, '0000320193-99-000001', "
                "'2099-01-01' from xbrl_facts where concept = :k and fiscal_year = 2024 "
                "and fiscal_period = 'FY' and period_start is not null limit 1"
            ),
            {"k": revenue},
        )

    async def gold(concept: str) -> list[str]:
        q = Question.model_validate(
            {
                "id": "lookup-001",
                "type": "lookup",
                "question": "What was the value?",
                "expected": NumericExpected(value=1, unit="USD"),
                "evidence": [
                    FactLocator(cik=AAPL.cik, concept=concept, fiscal_year=2024, fiscal_period="FY")
                ],
            }
        )
        ids = await gold_chunk_ids(worker_sessionmaker, q, "section_tables", None)
        async with tenant_session(worker_sessionmaker, tenant_id=None, user_id=None) as s:
            return list(
                (
                    await s.execute(
                        text("select text from chunks where id = any(:i)"), {"i": list(ids)}
                    )
                )
                .scalars()
                .all()
            )

    assert any("391,035" in t for t in await gold(revenue))
    assert any("6.08" in t for t in await gold("EarningsPerShareDiluted"))
