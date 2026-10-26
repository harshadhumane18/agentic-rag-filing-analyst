"""Tenancy: tenants, users, memberships, sessions, api_keys with forced RLS + auth.* functions.

Revision ID: 0002
"""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

TABLES = ("tenants", "users", "memberships", "sessions", "api_keys")

SCHEMA = """
CREATE TABLE tenants (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    slug citext NOT NULL UNIQUE,
    name text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE users (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    email citext NOT NULL UNIQUE,
    password_hash text NOT NULL,
    display_name text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE memberships (
    user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    role text NOT NULL CHECK (role IN ('admin', 'analyst')),
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, tenant_id)
);
CREATE INDEX memberships_tenant_idx ON memberships (tenant_id);
CREATE TABLE sessions (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    token_hash bytea NOT NULL UNIQUE,
    user_id uuid NOT NULL,
    tenant_id uuid NOT NULL,
    expires_at timestamptz NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (user_id, tenant_id) REFERENCES memberships (user_id, tenant_id) ON DELETE CASCADE
);
CREATE TABLE api_keys (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    created_by uuid NOT NULL REFERENCES users(id),
    name text NOT NULL,
    prefix text NOT NULL,
    key_hash bytea NOT NULL UNIQUE,
    revoked_at timestamptz,
    last_used_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX api_keys_tenant_idx ON api_keys (tenant_id);
"""

POLICIES = """
CREATE POLICY tenant_isolation ON tenants USING (id = app_tenant_id());
CREATE POLICY tenant_isolation ON users USING (
    id = app_user_id()
    OR EXISTS (SELECT 1 FROM memberships m
               WHERE m.user_id = users.id AND m.tenant_id = app_tenant_id())
);
CREATE POLICY tenant_isolation ON memberships
    USING (tenant_id = app_tenant_id() OR user_id = app_user_id())
    WITH CHECK (tenant_id = app_tenant_id());
CREATE POLICY tenant_isolation ON sessions
    USING (tenant_id = app_tenant_id()) WITH CHECK (tenant_id = app_tenant_id());
CREATE POLICY tenant_isolation ON api_keys
    USING (tenant_id = app_tenant_id()) WITH CHECK (tenant_id = app_tenant_id());
"""

GRANTS = """
GRANT SELECT ON tenants, users, memberships TO fa_app;
GRANT SELECT, INSERT, DELETE ON sessions TO fa_app;
GRANT SELECT, INSERT ON api_keys TO fa_app;
GRANT UPDATE (revoked_at, last_used_at) ON api_keys TO fa_app;
"""

# The only paths that run before a tenant context exists. Each is SECURITY DEFINER (owned by
# the migration role), pins search_path, and returns the minimum columns the caller needs.
AUTH_FUNCTIONS = """
CREATE SCHEMA auth;
REVOKE ALL ON SCHEMA auth FROM PUBLIC;
GRANT USAGE ON SCHEMA auth TO fa_app;

CREATE FUNCTION auth.login_lookup(p_email citext)
RETURNS TABLE (user_id uuid, password_hash text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public AS $$
    SELECT u.id, u.password_hash FROM public.users u WHERE u.email = p_email
$$;

CREATE FUNCTION auth.user_teams(p_user_id uuid)
RETURNS TABLE (tenant_id uuid, slug citext, role text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public AS $$
    SELECT t.id, t.slug, m.role FROM public.memberships m
    JOIN public.tenants t ON t.id = m.tenant_id
    WHERE m.user_id = p_user_id ORDER BY t.slug
$$;

CREATE FUNCTION auth.resolve_session(p_token_hash bytea)
RETURNS TABLE (user_id uuid, tenant_id uuid, role text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public AS $$
    SELECT s.user_id, s.tenant_id, m.role FROM public.sessions s
    JOIN public.memberships m ON m.user_id = s.user_id AND m.tenant_id = s.tenant_id
    WHERE s.token_hash = p_token_hash AND s.expires_at > now()
$$;

CREATE FUNCTION auth.resolve_api_key(p_key_hash bytea)
RETURNS TABLE (api_key_id uuid, tenant_id uuid, created_by uuid)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public AS $$
    SELECT k.id, k.tenant_id, k.created_by FROM public.api_keys k
    WHERE k.key_hash = p_key_hash AND k.revoked_at IS NULL
$$;

REVOKE EXECUTE ON ALL FUNCTIONS IN SCHEMA auth FROM PUBLIC;
GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA auth TO fa_app;
"""


def upgrade() -> None:
    op.execute(SCHEMA)
    for t in TABLES:
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
    op.execute(POLICIES)
    op.execute(GRANTS)
    op.execute(AUTH_FUNCTIONS)


def downgrade() -> None:
    op.execute("DROP SCHEMA auth CASCADE")
    op.execute("DROP TABLE api_keys, sessions, memberships, users, tenants CASCADE")
