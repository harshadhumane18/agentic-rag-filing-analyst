from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from filing_analyst.db.tenant import tenant_session
from filing_analyst.llm.accounting import CallRecord, CallRecorder
from filing_analyst.llm.cache import LlmCache
from filing_analyst.llm.errors import ErrorKind
from filing_analyst.llm.types import ChatResponse, DataClass, ToolCall, Usage
from tests.factories import TenantWorld

SM = async_sessionmaker[AsyncSession]
RESP = ChatResponse(
    content="hi",
    tool_calls=[ToolCall(id="1", name="f", arguments={"a": 1})],
    finish_reason="stop",
    usage=Usage(input_tokens=3, output_tokens=1),
    provider="groq",
    model="m",
    latency_ms=5,
)


def record(tenant_id: UUID | None, status: str = "ok") -> CallRecord:
    return CallRecord(
        request_id="r1",
        tenant_id=tenant_id,
        role="reasoning",
        provider="groq",
        model="m",
        data_class=DataClass.PUBLIC,
        status=status,  # type: ignore[arg-type]
        error_kind=ErrorKind.SERVER if status == "error" else None,
        attempt=0,
        input_tokens=3,
        output_tokens=1,
        latency_ms=5,
        cost_usd=None,
    )


async def test_cache_roundtrip(app_sessionmaker: SM) -> None:
    cache = LlmCache(app_sessionmaker)
    assert await cache.get("k" * 64) is None
    await cache.put("k" * 64, RESP)
    await cache.put("k" * 64, RESP)  # idempotent
    got = await cache.get("k" * 64)
    assert got is not None and got.cached is True
    assert got.model_copy(update={"cached": False}) == RESP


async def test_call_records_are_tenant_scoped(
    app_sessionmaker: SM, two_tenants: tuple[TenantWorld, TenantWorld]
) -> None:
    a, b = two_tenants
    rec = CallRecorder(app_sessionmaker)
    await rec.record(record(a.tenant_id))
    await rec.record(record(b.tenant_id, status="error"))
    await rec.record(record(None))
    async with tenant_session(app_sessionmaker, tenant_id=a.tenant_id, user_id=None) as s:
        assert (await s.execute(text("select tenant_id from llm_calls"))).scalars().all() == [
            a.tenant_id
        ]
    async with tenant_session(app_sessionmaker, tenant_id=None, user_id=None) as s:
        assert (await s.execute(text("select tenant_id from llm_calls"))).scalars().all() == [None]
