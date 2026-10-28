import threading
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from filing_analyst.agent.calc_client import CalcClient
from filing_analyst.agent.coverage import Coverage
from filing_analyst.agent.deps import AgentDeps
from filing_analyst.agent.nli import NliScores
from filing_analyst.agent.tools import default_registry
from filing_analyst.corpus.manifest import load_concepts, load_corpus
from filing_analyst.memory.store import MemoryStore
from filing_analyst.retrieval.rerank import IdentityReranker
from filing_analyst.retrieval.retriever import Retriever
from filing_analyst.retrieval.rewrite import load_synonyms
from filing_analyst.retrieval.types import load_retrieval_config
from filing_analyst.xbrl.facts import FinancialFacts, parse_companyfacts, upsert_facts
from tests.embedders import HashEmbedder
from tests.fixtures_util import load_json

CONFIG = Path(__file__).resolve().parents[3] / "config"
SM = async_sessionmaker[AsyncSession]


class FakeSec:
    async def get_json(self, url: str, *, ttl_s: float | None = None) -> Any:
        return {"0": {"cik_str": 37996, "ticker": "F", "title": "FORD MOTOR CO"}}


class AlwaysNli:
    def scores(self, pairs: list[tuple[str, str]]) -> list[NliScores]:
        return [NliScores(0.9, 0.0) for _ in pairs]


@pytest.fixture
async def calc_url() -> AsyncIterator[str]:
    from calc.server import make_server

    srv = make_server("127.0.0.1", 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


@pytest.fixture
async def agent_deps(
    mini_corpus: None, worker_sessionmaker: SM, app_sessionmaker: SM, calc_url: str
) -> AsyncIterator[AgentDeps]:
    corpus = load_corpus(CONFIG / "corpus.yaml")
    aapl = next(c for c in corpus.companies if c.ticker == "AAPL")
    await upsert_facts(
        worker_sessionmaker, parse_companyfacts(load_json("companyfacts_aapl.json"), aapl).rows
    )
    calc = CalcClient(calc_url)
    retriever = Retriever(
        app_sessionmaker,
        HashEmbedder(),
        IdentityReranker(),
        corpus.companies,
        load_synonyms(CONFIG / "synonyms.yaml"),
        load_retrieval_config(CONFIG / "retrieval.yaml"),
    )
    yield AgentDeps(
        llm=None,  # type: ignore[arg-type]  # tools don't call the LLM
        sm_app=app_sessionmaker,
        retriever=retriever,
        facts=FinancialFacts(app_sessionmaker, load_concepts(CONFIG / "concepts.yaml")),
        calc=calc,
        nli=AlwaysNli(),
        coverage=Coverage(app_sessionmaker, FakeSec()),
        registry=default_registry(),
        companies=corpus.companies,
        memories=MemoryStore(app_sessionmaker, HashEmbedder()),
    )
    await calc.aclose()
