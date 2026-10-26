"""Transaction-scoped tenant context for RLS.

Every query that touches tenant data runs inside `tenant_session`, which sets
`app.tenant_id` / `app.user_id` with set_config(..., is_local => true). The settings die
with the transaction, so a pooled connection never carries one request's tenant into
the next. Passing None sets '' and the policies match nothing (fail closed).
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

_SET_CONTEXT = text(
    "select set_config('app.tenant_id', :tenant_id, true), "
    "set_config('app.user_id', :user_id, true)"
)


@asynccontextmanager
async def tenant_session(
    sm: async_sessionmaker[AsyncSession], *, tenant_id: UUID | None, user_id: UUID | None
) -> AsyncIterator[AsyncSession]:
    async with sm() as session, session.begin():
        await session.execute(
            _SET_CONTEXT,
            {
                "tenant_id": str(tenant_id) if tenant_id else "",
                "user_id": str(user_id) if user_id else "",
            },
        )
        yield session
