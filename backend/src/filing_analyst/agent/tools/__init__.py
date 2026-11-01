"""The agent's tool allowlist (spec 8.2)."""

from filing_analyst.agent.tools import calculate, compare, facts, ingest, search
from filing_analyst.agent.tools.registry import Registry


def default_registry() -> Registry:
    return Registry([search.TOOL, facts.TOOL, calculate.TOOL, compare.TOOL, ingest.TOOL])
