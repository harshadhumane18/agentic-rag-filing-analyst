"""Job kind → handler registry (filled by the ingestion pipeline and notes pipeline)."""

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from filing_analyst.config import Settings
from filing_analyst.jobs.worker import Handler


async def build_handlers(
    settings: Settings, sm: async_sessionmaker[AsyncSession]
) -> dict[str, Handler]:
    return {}
