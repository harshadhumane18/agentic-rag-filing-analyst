from decimal import Decimal

from filing_analyst.llm.accounting import cost_usd
from filing_analyst.llm.cache import cache_key
from filing_analyst.llm.config import Price
from filing_analyst.llm.types import ChatRequest, Message, Usage

REQ = ChatRequest(messages=[Message(role="user", content="x")], temperature=0)


def test_cache_key_stable_and_sensitive() -> None:
    assert cache_key("groq", "m", REQ) == cache_key("groq", "m", REQ.model_copy())
    assert cache_key("groq", "m", REQ) != cache_key(
        "groq", "m", REQ.model_copy(update={"temperature": 0.5})
    )
    assert cache_key("groq", "m", REQ) != cache_key("gemini", "m", REQ)
    assert cache_key("groq", "m", REQ) != cache_key("groq", "m2", REQ)
    assert len(cache_key("groq", "m", REQ)) == 64


def test_cost_usd() -> None:
    prices = {"groq/m": Price(input_per_mtok=1.0, output_per_mtok=2.0)}
    assert cost_usd(
        prices, "groq", "m", Usage(input_tokens=1_000_000, output_tokens=500_000)
    ) == Decimal("2.000000")
    assert cost_usd(prices, "groq", "m", Usage(input_tokens=1, output_tokens=0)) == Decimal(
        "0.000001"
    )
    assert cost_usd({}, "groq", "m", Usage(input_tokens=1, output_tokens=1)) is None
    assert cost_usd(prices, "groq", "m", None) is None
