"""Job kind → handler registry."""

from functools import partial

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from filing_analyst.config import Settings
from filing_analyst.corpus.manifest import load_concepts, load_corpus
from filing_analyst.ingest.embed import get_embedder
from filing_analyst.ingest.pipeline import Deps, ingest_company, ingest_filing, load_xbrl
from filing_analyst.jobs.worker import Handler
from filing_analyst.notes.pipeline import NoteDeps, ingest_note
from filing_analyst.sec.client import EdgarClient

CONFIG_DIR = "config"


async def build_handlers(
    settings: Settings, sm: async_sessionmaker[AsyncSession]
) -> dict[str, Handler]:
    if not settings.sec_user_agent:
        raise SystemExit("SEC_USER_AGENT is required for ingestion")
    from pathlib import Path

    deps = Deps(
        sm=sm,
        edgar=EdgarClient(
            settings.sec_user_agent, settings.sec_rate_limit_per_s, settings.data_dir
        ),
        embedder=get_embedder(settings),
        corpus=load_corpus(Path(CONFIG_DIR) / "corpus.yaml"),
        concepts=load_concepts(Path(CONFIG_DIR) / "concepts.yaml"),
        strategies=tuple(settings.chunk_strategies),
    )
    note_deps = NoteDeps(sm=sm, embedder=deps.embedder, data_dir=settings.data_dir)
    return {
        "ingest_company": partial(ingest_company, deps),
        "ingest_filing": partial(ingest_filing, deps),
        "load_xbrl": partial(load_xbrl, deps),
        "ingest_note": partial(ingest_note, note_deps),
    }
