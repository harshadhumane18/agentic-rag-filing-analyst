"""API keys get their own identity (M10 10.1).

Before: a key resolved to its creator's user id, so owner-only data (conversations, runs,
memories) was reachable with a key. Now every key has a service user (kind = 'service', no
usable password, analyst membership in the key's team), plus scopes and an optional expiry.
Keys are created through auth.create_api_key so the app role never inserts users. A key still
stops working when its creator leaves the team.

Revision ID: 0013
"""

from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None

UP = """
ALTER TABLE users ADD COLUMN kind text NOT NULL DEFAULT 'human'
    CHECK (kind IN ('human', 'service'));
GRANT SELECT (kind) ON users TO fa_app;

ALTER TABLE api_keys
    ADD COLUMN principal_user_id uuid REFERENCES users(id) ON DELETE CASCADE,
    ADD COLUMN scopes text[] NOT NULL DEFAULT '{read,ask}'
        CHECK (scopes <@ ARRAY['read', 'ask']::text[] AND cardinality(scopes) > 0),
    ADD COLUMN expires_at timestamptz;

-- one service user per existing key ('!' matches no argon2 hash: it can never log in)
DO $$
DECLARE k record; v_user uuid;
BEGIN
    FOR k IN SELECT id, tenant_id, name FROM api_keys WHERE principal_user_id IS NULL LOOP
        INSERT INTO users (email, password_hash, display_name, kind)
        VALUES ('key-' || k.id || '@keys.invalid', '!', 'API key: ' || k.name, 'service')
        RETURNING id INTO v_user;
        INSERT INTO memberships (user_id, tenant_id, role) VALUES (v_user, k.tenant_id, 'analyst');
        UPDATE api_keys SET principal_user_id = v_user WHERE id = k.id;
    END LOOP;
END $$;
ALTER TABLE api_keys ALTER COLUMN principal_user_id SET NOT NULL;

CREATE FUNCTION auth.create_api_key(
    p_name text, p_prefix text, p_hash bytea, p_scopes text[], p_expires_at timestamptz
) RETURNS TABLE (id uuid, principal_user_id uuid)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE v_tenant uuid := auth.require_team_admin(); v_key uuid := gen_random_uuid(); v_user uuid;
BEGIN
    INSERT INTO public.users (email, password_hash, display_name, kind)
    VALUES ('key-' || v_key || '@keys.invalid', '!', 'API key: ' || p_name, 'service')
    RETURNING users.id INTO v_user;
    INSERT INTO public.memberships (user_id, tenant_id, role) VALUES (v_user, v_tenant, 'analyst');
    INSERT INTO public.api_keys
        (id, tenant_id, created_by, name, prefix, key_hash, principal_user_id, scopes, expires_at)
    VALUES (v_key, v_tenant, app_user_id(), p_name, p_prefix, p_hash, v_user, p_scopes,
            p_expires_at);
    RETURN QUERY SELECT v_key, v_user;
END $$;

DROP FUNCTION auth.resolve_api_key(bytea);
CREATE FUNCTION auth.resolve_api_key(p_key_hash bytea)
RETURNS TABLE (api_key_id uuid, tenant_id uuid, principal_user_id uuid, scopes text[])
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public AS $$
    SELECT k.id, k.tenant_id, k.principal_user_id, k.scopes FROM public.api_keys k
    JOIN public.memberships m ON m.user_id = k.created_by AND m.tenant_id = k.tenant_id
    WHERE k.key_hash = p_key_hash AND k.revoked_at IS NULL
      AND (k.expires_at IS NULL OR k.expires_at > now())
$$;

CREATE OR REPLACE FUNCTION auth.login_lookup(p_email citext)
RETURNS TABLE (user_id uuid, password_hash text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public AS $$
    SELECT u.id, u.password_hash FROM public.users u WHERE u.email = p_email AND u.kind = 'human'
$$;

REVOKE EXECUTE ON FUNCTION auth.create_api_key(text, text, bytea, text[], timestamptz) FROM PUBLIC;
REVOKE EXECUTE ON FUNCTION auth.resolve_api_key(bytea) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION auth.create_api_key(text, text, bytea, text[], timestamptz) TO fa_app;
GRANT EXECUTE ON FUNCTION auth.resolve_api_key(bytea) TO fa_app;
"""

DOWN = """
DROP FUNCTION auth.create_api_key(text, text, bytea, text[], timestamptz);
DROP FUNCTION auth.resolve_api_key(bytea);
CREATE FUNCTION auth.resolve_api_key(p_key_hash bytea)
RETURNS TABLE (api_key_id uuid, tenant_id uuid, created_by uuid)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public AS $$
    SELECT k.id, k.tenant_id, k.created_by FROM public.api_keys k
    JOIN public.memberships m ON m.user_id = k.created_by AND m.tenant_id = k.tenant_id
    WHERE k.key_hash = p_key_hash AND k.revoked_at IS NULL
$$;
REVOKE EXECUTE ON FUNCTION auth.resolve_api_key(bytea) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION auth.resolve_api_key(bytea) TO fa_app;
CREATE OR REPLACE FUNCTION auth.login_lookup(p_email citext)
RETURNS TABLE (user_id uuid, password_hash text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public AS $$
    SELECT u.id, u.password_hash FROM public.users u WHERE u.email = p_email
$$;
ALTER TABLE api_keys DROP COLUMN principal_user_id, DROP COLUMN scopes, DROP COLUMN expires_at;
DELETE FROM users WHERE kind = 'service';
ALTER TABLE users DROP COLUMN kind;
"""


def upgrade() -> None:
    op.execute(UP)


def downgrade() -> None:
    op.execute(DOWN)
