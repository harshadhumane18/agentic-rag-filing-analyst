"""Query rewriting: per-company sub-queries for comparisons, financial synonym variants, and an
optional LLM rewrite (measured in the benchmark like every other stage)."""

import json
import re
from dataclasses import replace
from pathlib import Path

import yaml

from filing_analyst.llm.errors import ErrorKind, ProviderError
from filing_analyst.llm.protocols import ChatClient
from filing_analyst.llm.types import ChatRequest, DataClass, Message
from filing_analyst.retrieval.types import Filters, RetrievalQuery

MAX_VARIANTS = 2
Synonyms = list[list[str]]


def load_synonyms(path: Path) -> Synonyms:
    return [[str(t).lower() for t in group] for group in yaml.safe_load(path.read_text()).values()]


def _variants(text: str, synonyms: Synonyms) -> list[str]:
    lower = text.lower()
    for group in synonyms:
        for term in group:
            m = re.search(rf"(?<!\w){re.escape(term)}(?!\w)", lower)
            if m:
                siblings = [s for s in group if s != term][:MAX_VARIANTS]
                return [text[: m.start()] + s + text[m.end() :] for s in siblings]
    return []


def rule_rewrite(text: str, filters: Filters, synonyms: Synonyms) -> list[RetrievalQuery]:
    if len(filters.tickers) >= 2:  # comparison: one filtered sub-query per company
        return [
            RetrievalQuery(text=text, filters=replace(filters, tickers=frozenset({t})))
            for t in sorted(filters.tickers)
        ]
    return [RetrievalQuery(text=t, filters=filters) for t in [text, *_variants(text, synonyms)]]


REWRITE_SYSTEM = (
    "Rewrite the user's question about SEC filings into at most 3 short search queries that "
    'would find the answer in 10-K/10-Q text. Return JSON {"queries": [str]}.'
)


async def llm_rewrite(client: ChatClient, text: str, data_class: DataClass) -> list[str]:
    req = ChatRequest(
        messages=[
            Message(role="system", content=REWRITE_SYSTEM),
            Message(role="user", content=text),
        ],
        response_format="json_object",
        max_tokens=200,
        reasoning_effort="low",
    )
    try:
        resp = await client.chat(req, role="fast", data_class=data_class)
    except ProviderError as exc:
        # Groq validates JSON mode server-side; a malformed rewrite just adds no queries.
        if exc.kind is ErrorKind.BAD_REQUEST and exc.detail == "json_validate_failed":
            return []
        raise
    try:
        queries = json.loads(resp.content or "").get("queries", [])
    except (ValueError, AttributeError):
        return []
    return [str(q) for q in queries if str(q).strip()][:3]
