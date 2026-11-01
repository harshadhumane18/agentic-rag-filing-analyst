import statistics
import time
from pathlib import Path
from uuid import UUID

import pytest
import respx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from filing_analyst.auth.principal import Principal, Role
from filing_analyst.db.tenant import tenant_session
from filing_analyst.ingest.pipeline import Deps, ingest_filing
from filing_analyst.retrieval.rerank import CrossEncoderReranker, IdentityReranker, Reranker
from filing_analyst.retrieval.retriever import Retriever
from filing_analyst.retrieval.rewrite import load_synonyms
from filing_analyst.retrieval.types import Filters, RetrievalConfig, RetrievalQuery
from tests.embedders import HashEmbedder
from tests.factories import TenantWorld
from tests.fixtures_util import filing_index
from tests.integration.test_ingest_pipeline import CONFIG, ctx, filing_payload, mock_document

SM = async_sessionmaker[AsyncSession]
TICKERS = {"0000320193": "AAPL", "0000104169": "WMT"}


@pytest.fixture
async def two_company_corpus(deps: Deps) -> None:
    """Apple FY2024 and Walmart FY2024 10-K fixtures, section_tables only (HashEmbedder)."""
    with respx.mock:
        for row in filing_index():
            if row["form"] == "10-K":
                mock_document(row)
                payload = filing_payload(row) | {"strategies": ["section_tables"]}
                await ingest_filing(deps, ctx("ingest_filing", payload))


def retriever(sm: SM, deps: Deps, reranker: Reranker | None = None, **cfg: object) -> Retriever:
    return Retriever(
        sm,
        HashEmbedder(),
        reranker or IdentityReranker(),
        deps.corpus.companies,
        load_synonyms(CONFIG / "synonyms.yaml"),
        RetrievalConfig.model_validate(cfg),
    )


async def tickers_of(sm: SM, ids: list[UUID], principal: Principal | None = None) -> list[str]:
    async with tenant_session(
        sm,
        tenant_id=principal.tenant_id if principal else None,
        user_id=principal.user_id if principal else None,
    ) as s:
        rows = dict(
            (
                await s.execute(
                    text("select id, company_cik from chunks where id = any(:i)"), {"i": ids}
                )
            ).all()
        )
    return [TICKERS[rows[i]] for i in ids]


async def test_multi_part_question_retrieves_both_companies(
    two_company_corpus: None, deps: Deps, app_sessionmaker: SM
) -> None:
    r = retriever(app_sessionmaker, deps)
    hits = await r.search(RetrievalQuery("Compare Apple and Walmart net sales growth", k=8), None)
    got = await tickers_of(app_sessionmaker, [h.ref.chunk_id for h in hits])
    assert len(hits) == 8 and got.count("AAPL") >= 4 and got.count("WMT") >= 4


async def test_explicit_filters_override_extracted(
    two_company_corpus: None, deps: Deps, app_sessionmaker: SM
) -> None:
    r = retriever(app_sessionmaker, deps)
    q = RetrievalQuery("Apple net sales", Filters(tickers=frozenset({"WMT"})), k=5)
    hits = await r.search(q, None)
    assert hits and set(await tickers_of(app_sessionmaker, [h.ref.chunk_id for h in hits])) == {
        "WMT"
    }


@pytest.mark.parametrize(
    ("cfg", "keys"),
    [
        ({"keyword": True, "vector": False, "rerank": False}, {"keyword", "rrf"}),
        ({"keyword": False, "vector": True, "rerank": False}, {"vector", "rrf"}),
        ({"keyword": True, "vector": True, "rerank": True}, {"keyword", "vector", "rrf", "rerank"}),
    ],
)
async def test_stage_toggles_shape_stage_scores(
    two_company_corpus: None,
    deps: Deps,
    app_sessionmaker: SM,
    cfg: dict[str, bool],
    keys: set[str],
) -> None:
    hits = await retriever(app_sessionmaker, deps, **cfg).search(
        RetrievalQuery("What risks does Apple describe about net sales?"), None
    )
    assert hits and set().union(*(h.stage_scores for h in hits)) == keys
    assert all("rrf" in h.stage_scores for h in hits)
    if cfg["rerank"]:
        assert [h.score for h in hits] == sorted((h.score for h in hits), reverse=True)


async def test_team_note_fused_and_tenant_isolated(
    two_company_corpus: None,
    deps: Deps,
    worker_sessionmaker: SM,
    app_sessionmaker: SM,
    two_tenants: tuple[TenantWorld, TenantWorld],
) -> None:
    a, b = two_tenants
    note_text = "Apple zephyrine channel checks suggest net sales upside."
    vec = "[" + ",".join(f"{x:.7g}" for x in HashEmbedder().embed_query(note_text)) + "]"
    async with tenant_session(worker_sessionmaker, tenant_id=a.tenant_id, user_id=None) as s:
        doc = (
            await s.execute(
                text(
                    "insert into documents (tenant_id, source_kind, title, text, content_hash, "
                    "parser_version) values (:t, 'team_note', 'n', :x, '\\x01', '2') returning id"
                ),
                {"t": a.tenant_id, "x": note_text},
            )
        ).scalar_one()
        note = (
            await s.execute(
                text(
                    "insert into chunks (document_id, tenant_id, strategy, ordinal, kind, text, "
                    "embed_text, char_start, char_end, source_kind, company_cik, embedding) values "
                    "(:d, :t, 'section_tables', 0, 'text', :x, :x, 0, 10, 'team_note', "
                    "'0000320193', cast(:v as vector)) returning id"
                ),
                {"d": doc, "t": a.tenant_id, "x": note_text, "v": vec},
            )
        ).scalar_one()
    r = retriever(app_sessionmaker, deps)
    q = RetrievalQuery("Apple zephyrine net sales", k=8)

    def principal(w: TenantWorld) -> Principal:
        return Principal(w.admin_id, w.tenant_id, Role.ANALYST, "session")

    seen_a = [h.ref for h in await r.search(q, principal(a))]
    assert any(ref.chunk_id == note and ref.source_kind == "team_note" for ref in seen_a)
    assert any(ref.source_kind == "filing" for ref in seen_a)  # fused with filing chunks
    for p in (principal(b), None):
        assert note not in [h.ref.chunk_id for h in await r.search(q, p)]


@pytest.mark.model
@pytest.mark.perf  # run on an idle machine: make eval-retrieval-latency
async def test_search_latency_with_real_reranker(
    two_company_corpus: None, deps: Deps, app_sessionmaker: SM
) -> None:
    reranker = CrossEncoderReranker(
        "Xenova/ms-marco-MiniLM-L-6-v2", Path.home() / ".cache" / "fastembed"
    )
    r = retriever(app_sessionmaker, deps, reranker)
    q = RetrievalQuery("Compare Apple and Walmart net sales growth in fiscal 2024", k=8)
    await r.search(q, None)  # warm-up
    times = []
    for _ in range(20):
        t0 = time.perf_counter()
        await r.search(q, None)
        times.append(time.perf_counter() - t0)
    p95 = statistics.quantiles(times, n=20)[-1]
    print(f"\nretrieval p95 {p95 * 1000:.0f} ms (median {statistics.median(times) * 1000:.0f} ms)")
    assert p95 < 1.5


async def test_hybrid_pipeline_answers_with_shared_prompt(
    two_company_corpus: None, deps: Deps, app_sessionmaker: SM
) -> None:
    from filing_analyst.evals.hybrid import HybridPipeline
    from filing_analyst.evals.naive import ANSWER_SYSTEM
    from filing_analyst.llm.types import DataClass
    from tests.integration.test_naive_pipeline import FakeLlm, Q

    llm = FakeLlm(
        '{"answer": "x", "abstain": false, "claims": '
        '[{"text": "x", "kind": "textual", "citations": [1]}]}'
    )
    p = HybridPipeline(retriever(app_sessionmaker, deps), llm, lambda q: DataClass.PUBLIC)
    out = await p.answer(Q, None)
    assert llm.calls[0][0].messages[0].content == ANSWER_SYSTEM
    assert out.answer.claims[0].citations[0] == out.retrieved[0].ref
    assert p.config()["pipeline"] == "hybrid" and p.config()["rerank"] is True
