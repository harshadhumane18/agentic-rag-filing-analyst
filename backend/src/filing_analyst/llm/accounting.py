"""Per-call accounting: tokens, latency and as-if-paid cost (metadata only, RLS-scoped)."""

from dataclasses import asdict, dataclass
from decimal import Decimal
from typing import Literal
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from filing_analyst.db.tenant import tenant_session
from filing_analyst.llm.config import Price
from filing_analyst.llm.errors import ErrorKind
from filing_analyst.llm.types import DataClass, Usage

_MICRO = Decimal("0.000001")
_COLUMNS = (
    "request_id",
    "tenant_id",
    "role",
    "provider",
    "model",
    "data_class",
    "status",
    "error_kind",
    "attempt",
    "input_tokens",
    "output_tokens",
    "latency_ms",
    "cost_usd",
)
_INSERT = text(
    f"insert into llm_calls ({', '.join(_COLUMNS)}) "  # noqa: S608 - fixed column names, bound values
    f"values ({', '.join(':' + c for c in _COLUMNS)})"
)


def cost_usd(
    prices: dict[str, Price], provider: str, model: str, usage: Usage | None
) -> Decimal | None:
    price = prices.get(f"{provider}/{model}")
    if price is None or usage is None:
        return None
    total = (
        Decimal(usage.input_tokens) * Decimal(str(price.input_per_mtok))
        + Decimal(usage.output_tokens) * Decimal(str(price.output_per_mtok))
    ) / Decimal(1_000_000)
    return total.quantize(_MICRO)


@dataclass(frozen=True)
class CallRecord:
    request_id: str | None
    tenant_id: UUID | None
    role: str
    provider: str
    model: str
    data_class: DataClass
    status: Literal["ok", "error", "cache_hit"]
    error_kind: ErrorKind | None
    attempt: int
    input_tokens: int | None
    output_tokens: int | None
    latency_ms: int
    cost_usd: Decimal | None


class CallRecorder:
    def __init__(self, sm: async_sessionmaker[AsyncSession]) -> None:
        self._sm = sm

    async def record(self, rec: CallRecord) -> None:
        values = asdict(rec)
        values["data_class"] = rec.data_class.value
        values["error_kind"] = rec.error_kind.value if rec.error_kind else None
        async with tenant_session(self._sm, tenant_id=rec.tenant_id, user_id=None) as s:
            await s.execute(_INSERT, values)
