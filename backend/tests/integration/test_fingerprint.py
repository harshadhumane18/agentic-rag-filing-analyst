"""The eval config hash must change when the corpus does (roadmap M9 9.8): re-ingestion or
re-chunking can't silently resume a run measured on different evidence."""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from filing_analyst.db.tenant import tenant_session
from filing_analyst.evals.fingerprint import corpus_fingerprint
from tests.corpus_helpers import add_chunk, add_document
from tests.factories import TenantWorld

SM = async_sessionmaker[AsyncSession]
MODELS = {"embedding": "BAAI/bge-small-en-v1.5"}


async def edit_one_chunk(sm: SM, source_kind: str) -> None:
    async with tenant_session(sm, tenant_id=None, user_id=None) as s:
        res = await s.execute(
            text(
                "update chunks set text = text || ' (edited)' where id = "
                "(select id from chunks where source_kind = :k and strategy = 'section_tables' "
                "order by id limit 1)"
            ),
            {"k": source_kind},
        )
        assert res.rowcount == 1  # type: ignore[attr-defined]


async def test_filing_chunk_change_changes_fingerprint(
    mini_corpus: None, worker_sessionmaker: SM
) -> None:
    before = await corpus_fingerprint(worker_sessionmaker, "section_tables", MODELS)
    assert before == await corpus_fingerprint(worker_sessionmaker, "section_tables", MODELS)
    await edit_one_chunk(worker_sessionmaker, "filing")
    assert await corpus_fingerprint(worker_sessionmaker, "section_tables", MODELS) != before


async def test_team_notes_do_not_change_fingerprint(
    worker_sessionmaker: SM, two_tenants: tuple[TenantWorld, TenantWorld]
) -> None:
    a, _ = two_tenants
    before = await corpus_fingerprint(worker_sessionmaker, "section", MODELS)
    async with tenant_session(worker_sessionmaker, tenant_id=a.tenant_id, user_id=None) as s:
        doc = await add_document(s, tenant_id=a.tenant_id, kind="team_note")
        await add_chunk(s, doc, tenant_id=a.tenant_id, source_kind="team_note")
    assert await corpus_fingerprint(worker_sessionmaker, "section", MODELS) == before
    async with tenant_session(worker_sessionmaker, tenant_id=None, user_id=None) as s:
        await add_chunk(s, await add_document(s, tenant_id=None), tenant_id=None)
    assert await corpus_fingerprint(worker_sessionmaker, "section", MODELS) != before  # control


async def test_model_ids_change_fingerprint(mini_corpus: None, worker_sessionmaker: SM) -> None:
    a = await corpus_fingerprint(worker_sessionmaker, "section_tables", MODELS)
    b = await corpus_fingerprint(worker_sessionmaker, "section_tables", {"embedding": "other"})
    assert a != b
