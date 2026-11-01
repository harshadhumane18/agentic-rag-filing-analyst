"""Everything the agent's nodes and tools need, built once per process."""

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from filing_analyst.agent.calc_client import CalcClient
from filing_analyst.agent.nli import NliModel
from filing_analyst.agent.state import Budgets
from filing_analyst.corpus.manifest import Company
from filing_analyst.llm.protocols import ChatClient
from filing_analyst.retrieval.retriever import Retriever
from filing_analyst.xbrl.facts import FinancialFacts

if TYPE_CHECKING:
    from filing_analyst.agent.coverage import Coverage
    from filing_analyst.agent.injection_model import InjectionClassifier
    from filing_analyst.agent.tools.registry import Registry
    from filing_analyst.memory.store import MemoryStore


@dataclass(frozen=True)
class AgentDeps:
    llm: ChatClient
    sm_app: async_sessionmaker[AsyncSession]
    retriever: Retriever
    facts: FinancialFacts
    calc: CalcClient
    nli: NliModel
    coverage: "Coverage"
    registry: "Registry"
    budgets: Budgets = Budgets()
    chat_kwargs: dict[str, Any] = field(default_factory=dict)  # eval pins
    companies: list[Company] = field(default_factory=list)  # the corpus, for the scope guard
    memories: "MemoryStore | None" = None  # long-term memory (None: disabled)
    context_budget_tokens: int = 1_500  # conversation turns kept verbatim (spec 10)
    max_prompt_tokens: int = 6_000  # act prompt size before old tool rounds are stubbed further
    nli_threshold: float = 0.5  # textual-claim entailment cut-off (calibrated, ADR-0010)
    # second-layer injection classifier (ADR-0014); None: patterns only
    injection_classifier: "InjectionClassifier | None" = None
    injection_threshold: float = 0.95
