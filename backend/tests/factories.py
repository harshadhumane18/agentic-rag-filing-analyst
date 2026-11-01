"""Owner-role data factories and tenancy fixtures (owner = superuser, bypasses RLS)."""

import hashlib
import secrets
from dataclasses import dataclass
from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine


@dataclass(frozen=True)
class TenantWorld:
    tenant_id: UUID
    admin_id: UUID
    admin_email: str


async def make_tenant(owner_engine: AsyncEngine, slug: str) -> UUID:
    async with owner_engine.begin() as c:
        return UUID(
            str(
                (
                    await c.execute(
                        text("insert into tenants (slug, name) values (:s, :n) returning id"),
                        {"s": slug, "n": slug},
                    )
                ).scalar_one()
            )
        )


async def make_user(owner_engine: AsyncEngine, email: str, password_hash: str = "x") -> UUID:
    async with owner_engine.begin() as c:
        return UUID(
            str(
                (
                    await c.execute(
                        text(
                            "insert into users (email, password_hash, display_name) "
                            "values (:e, :h, :d) returning id"
                        ),
                        {"e": email, "h": password_hash, "d": email},
                    )
                ).scalar_one()
            )
        )


async def add_member(owner_engine: AsyncEngine, user_id: UUID, tenant_id: UUID, role: str) -> None:
    async with owner_engine.begin() as c:
        await c.execute(
            text("insert into memberships (user_id, tenant_id, role) values (:u, :t, :r)"),
            {"u": user_id, "t": tenant_id, "r": role},
        )


async def add_session(
    owner_engine: AsyncEngine, user_id: UUID, tenant_id: UUID, *, expired: bool = False
) -> bytes:
    token_hash = hashlib.sha256(secrets.token_bytes(16)).digest()
    interval = "-1 hour" if expired else "1 hour"
    async with owner_engine.begin() as c:
        await c.execute(
            text(
                "insert into sessions (token_hash, user_id, tenant_id, expires_at) "
                f"values (:h, :u, :t, now() + interval '{interval}')"
            ),
            {"h": token_hash, "u": user_id, "t": tenant_id},
        )
    return token_hash


async def add_api_key(
    owner_engine: AsyncEngine, tenant_id: UUID, created_by: UUID, *, revoked: bool = False
) -> bytes:
    """A key with its own service user (M10), the way auth.create_api_key makes one."""
    key_hash = hashlib.sha256(secrets.token_bytes(16)).digest()
    async with owner_engine.begin() as c:
        service = (
            await c.execute(
                text(
                    "insert into users (email, password_hash, display_name, kind) values "
                    "('key-' || gen_random_uuid() || '@keys.invalid', '!', 'API key: k', "
                    "'service') returning id"
                )
            )
        ).scalar_one()
        await c.execute(
            text(
                "insert into memberships (user_id, tenant_id, role) values (:s, :t, 'analyst')"
            ),
            {"s": service, "t": tenant_id},
        )
        await c.execute(
            text(
                "insert into api_keys (tenant_id, created_by, name, prefix, key_hash, "
                "principal_user_id, revoked_at) values (:t, :u, 'k', 'abcd1234', :h, :s, "
                + ("now()" if revoked else "null")
                + ")"
            ),
            {"t": tenant_id, "u": created_by, "h": key_hash, "s": service},
        )
    return key_hash


async def _world(owner_engine: AsyncEngine, slug: str) -> TenantWorld:
    tid = await make_tenant(owner_engine, slug)
    email = f"admin@{slug}.test"
    uid = await make_user(owner_engine, email)
    await add_member(owner_engine, uid, tid, "admin")
    return TenantWorld(tid, uid, email)


@pytest.fixture
async def two_tenants(owner_engine: AsyncEngine) -> tuple[TenantWorld, TenantWorld]:
    return await _world(owner_engine, "alpha"), await _world(owner_engine, "beta")


@pytest.fixture
async def two_tenants_with_rows(
    owner_engine: AsyncEngine, two_tenants: tuple[TenantWorld, TenantWorld]
) -> tuple[TenantWorld, TenantWorld]:
    for w in two_tenants:
        await add_session(owner_engine, w.admin_id, w.tenant_id)
        await add_api_key(owner_engine, w.tenant_id, w.admin_id)
    return two_tenants


def owner_col(table: str) -> str:
    return "id" if table in ("tenants", "users") else "tenant_id"
