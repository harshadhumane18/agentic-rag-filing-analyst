"""Security hardening from the M0 review.

- memberships: a session sees only its own team's rows (no cross-team rows for multi-team users)
- users: app role can no longer read password_hash (login goes through auth.login_lookup)
- auth.user_teams(): reads the user from the transaction context, not an arbitrary argument
- auth.resolve_api_key: a key works only while its creator is still a member of the key's team
- api_keys.created_by: deleting a user deletes the keys they created

Revision ID: 0004
"""

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
    DROP POLICY tenant_isolation ON memberships;
    CREATE POLICY tenant_isolation ON memberships
        USING (tenant_id = app_tenant_id()) WITH CHECK (tenant_id = app_tenant_id());

    REVOKE SELECT ON users FROM fa_app;
    GRANT SELECT (id, email, display_name, created_at) ON users TO fa_app;

    DROP FUNCTION auth.user_teams(uuid);
    CREATE FUNCTION auth.user_teams()
    RETURNS TABLE (tenant_id uuid, slug citext, role text)
    LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public AS $$
        SELECT t.id, t.slug, m.role FROM public.memberships m
        JOIN public.tenants t ON t.id = m.tenant_id
        WHERE m.user_id = public.app_user_id() ORDER BY t.slug
    $$;
    REVOKE EXECUTE ON FUNCTION auth.user_teams() FROM PUBLIC;
    GRANT EXECUTE ON FUNCTION auth.user_teams() TO fa_app;

    CREATE OR REPLACE FUNCTION auth.resolve_api_key(p_key_hash bytea)
    RETURNS TABLE (api_key_id uuid, tenant_id uuid, created_by uuid)
    LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public AS $$
        SELECT k.id, k.tenant_id, k.created_by FROM public.api_keys k
        JOIN public.memberships m ON m.user_id = k.created_by AND m.tenant_id = k.tenant_id
        WHERE k.key_hash = p_key_hash AND k.revoked_at IS NULL
    $$;

    ALTER TABLE api_keys DROP CONSTRAINT api_keys_created_by_fkey;
    ALTER TABLE api_keys ADD CONSTRAINT api_keys_created_by_fkey
        FOREIGN KEY (created_by) REFERENCES users(id) ON DELETE CASCADE;
    """)


def downgrade() -> None:
    op.execute("""
    ALTER TABLE api_keys DROP CONSTRAINT api_keys_created_by_fkey;
    ALTER TABLE api_keys ADD CONSTRAINT api_keys_created_by_fkey
        FOREIGN KEY (created_by) REFERENCES users(id);
    CREATE OR REPLACE FUNCTION auth.resolve_api_key(p_key_hash bytea)
    RETURNS TABLE (api_key_id uuid, tenant_id uuid, created_by uuid)
    LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public AS $$
        SELECT k.id, k.tenant_id, k.created_by FROM public.api_keys k
        WHERE k.key_hash = p_key_hash AND k.revoked_at IS NULL
    $$;
    DROP FUNCTION auth.user_teams();
    CREATE FUNCTION auth.user_teams(p_user_id uuid)
    RETURNS TABLE (tenant_id uuid, slug citext, role text)
    LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public AS $$
        SELECT t.id, t.slug, m.role FROM public.memberships m
        JOIN public.tenants t ON t.id = m.tenant_id
        WHERE m.user_id = p_user_id ORDER BY t.slug
    $$;
    REVOKE EXECUTE ON FUNCTION auth.user_teams(uuid) FROM PUBLIC;
    GRANT EXECUTE ON FUNCTION auth.user_teams(uuid) TO fa_app;
    GRANT SELECT ON users TO fa_app;
    DROP POLICY tenant_isolation ON memberships;
    CREATE POLICY tenant_isolation ON memberships
        USING (tenant_id = app_tenant_id() OR user_id = app_user_id())
        WITH CHECK (tenant_id = app_tenant_id());
    """)
