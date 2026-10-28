"""Build the agent's dependencies from settings (API lifespan, CLI, evals)."""

from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from filing_analyst.agent.calc_client import CalcClient
from filing_analyst.agent.coverage import Coverage, JsonSource
from filing_analyst.agent.deps import AgentDeps
from filing_analyst.agent.nli import OnnxNli
from filing_analyst.agent.state import Budgets
from filing_analyst.agent.tools import default_registry
from filing_analyst.config import Settings
from filing_analyst.corpus.manifest import load_concepts, load_corpus
from filing_analyst.ingest.embed import get_embedder
from filing_analyst.llm.protocols import ChatClient
from filing_analyst.memory.store import MemoryStore
from filing_analyst.retrieval.rerank import CrossEncoderReranker, IdentityReranker, Reranker
from filing_analyst.retrieval.retriever import Retriever
from filing_analyst.retrieval.rewrite import load_synonyms
from filing_analyst.retrieval.types import load_retrieval_config
from filing_analyst.xbrl.facts import FinancialFacts

CONFIG = Path("config")


def build_agent_deps(
    settings: Settings,
    sm_app: async_sessionmaker[AsyncSession],
    llm: ChatClient,
    sec: JsonSource | None,
) -> AgentDeps:
    rcfg = load_retrieval_config(settings.retrieval_config_path)
    models = settings.data_dir / "models"
    reranker: Reranker = (
        CrossEncoderReranker(rcfg.rerank_model, models, settings.embedding_threads)
        if rcfg.rerank
        else IdentityReranker()
    )
    companies = load_corpus(CONFIG / "corpus.yaml").companies
    embedder = get_embedder(settings)
    retriever = Retriever(
        sm_app,
        embedder,
        reranker,
        companies,
        load_synonyms(CONFIG / "synonyms.yaml"),
        rcfg,
        llm,
    )
    return AgentDeps(
        llm=llm,
        sm_app=sm_app,
        retriever=retriever,
        facts=FinancialFacts(sm_app, load_concepts(CONFIG / "concepts.yaml")),
        calc=CalcClient(settings.calc_url),
        nli=OnnxNli(settings.nli_repo, cache_dir=models / "nli"),
        coverage=Coverage(sm_app, sec),
        registry=default_registry(),
        companies=companies,
        memories=MemoryStore(sm_app, embedder),
        context_budget_tokens=settings.context_budget_tokens,
        nli_threshold=settings.nli_threshold,
        budgets=Budgets(
            settings.agent_max_steps, settings.agent_max_tokens, settings.agent_max_seconds
        ),
    )
