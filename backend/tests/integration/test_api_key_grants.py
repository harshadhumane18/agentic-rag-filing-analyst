"""Review M10 minors: the app role can't mint keys or forge audit rows directly."""

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from filing_analyst.db.tenant import tenant_session
from tests.factories import TenantWorld


async def test_app_role_cannot_insert_api_keys(app_sessionmaker, two_tenants) -> None:  # type: ignore[no-untyped-def]
    a, _ = two_tenants
    with pytest.raises(DBAPIError):
        async with tenant_session(app_sessionmaker, tenant_id=a.tenant_id, user_id=a.admin_id) as s:
            await s.execute(
                text(
                    "insert into api_keys (tenant_id, created_by, name, prefix, key_hash, "
                    "principal_user_id) values (:t, :u, 'x', 'abcd1234', '\\x01', :u)"
                ),
                {"t": a.tenant_id, "u": a.admin_id},
            )


async def test_audit_rows_take_tenant_and_actor_from_the_session(
    app_sessionmaker, two_tenants: tuple[TenantWorld, TenantWorld], owner_engine
) -> None:  # type: ignore[no-untyped-def]
    a, b = two_tenants
    async with tenant_session(app_sessionmaker, tenant_id=a.tenant_id, user_id=a.admin_id) as s:
        # tries to write into team b's log, as team b's admin
        await s.execute(
            text("select auth.audit(:t, :u, 'member.remove', 'x', null, '{}')"),
            {"t": b.tenant_id, "u": b.admin_id},
        )
    async with owner_engine.connect() as c:
        row = (
            await c.execute(
                text("select tenant_id, actor_user_id from audit_events where target = 'x'")
            )
        ).one()
    assert (row.tenant_id, row.actor_user_id) == (a.tenant_id, a.admin_id)
    with pytest.raises(DBAPIError):  # outside a session, only sign-in events may be anonymous
        async with tenant_session(app_sessionmaker, tenant_id=None, user_id=None) as s:
            await s.execute(text("select auth.audit(null, null, 'member.remove', 'y', null, '{}')"))
