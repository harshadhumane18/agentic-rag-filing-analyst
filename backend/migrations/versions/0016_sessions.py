"""Sessions (M10 10.8): idle timeout, sign out everywhere, purge.

A session now also ends after a stretch of inactivity (the caller passes the idle window, default
4 hours); resolving it refreshes last_seen_at at most once a minute, so an active analyst stays
signed in without a write on every request. auth.purge_sessions() deletes expired and idle rows
(called by the worker's reaper loop).

Revision ID: 0016
"""

from alembic import op

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None

UP = """
ALTER TABLE sessions ADD COLUMN last_seen_at timestamptz NOT NULL DEFAULT now();

DROP FUNCTION auth.resolve_session(bytea);
CREATE FUNCTION auth.resolve_session(p_token_hash bytea, p_idle_s int DEFAULT 14400)
RETURNS TABLE (user_id uuid, tenant_id uuid, role text)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, public AS $$
BEGIN
    UPDATE public.sessions SET last_seen_at = now()
    WHERE token_hash = p_token_hash AND last_seen_at < now() - interval '60 seconds'
      AND expires_at > now() AND last_seen_at > now() - make_interval(secs => p_idle_s);
    RETURN QUERY
    SELECT s.user_id, s.tenant_id, m.role FROM public.sessions s
    JOIN public.memberships m ON m.user_id = s.user_id AND m.tenant_id = s.tenant_id
    WHERE s.token_hash = p_token_hash AND s.expires_at > now()
      AND s.last_seen_at > now() - make_interval(secs => p_idle_s);
END $$;

CREATE FUNCTION auth.logout_everywhere() RETURNS int
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
    WITH gone AS (DELETE FROM public.sessions WHERE user_id = app_user_id() RETURNING 1)
    SELECT count(*)::int FROM gone
$$;

CREATE FUNCTION auth.purge_sessions(p_idle_s int DEFAULT 14400) RETURNS int
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
    WITH gone AS (
        DELETE FROM public.sessions
        WHERE expires_at <= now() OR last_seen_at <= now() - make_interval(secs => p_idle_s)
        RETURNING 1
    )
    SELECT count(*)::int FROM gone
$$;

REVOKE EXECUTE ON FUNCTION auth.resolve_session(bytea, int), auth.logout_everywhere(),
    auth.purge_sessions(int) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION auth.resolve_session(bytea, int), auth.logout_everywhere() TO fa_app;
GRANT EXECUTE ON FUNCTION auth.purge_sessions(int) TO fa_worker;
"""

DOWN = """
DROP FUNCTION auth.purge_sessions(int);
DROP FUNCTION auth.logout_everywhere();
DROP FUNCTION auth.resolve_session(bytea, int);
CREATE FUNCTION auth.resolve_session(p_token_hash bytea)
RETURNS TABLE (user_id uuid, tenant_id uuid, role text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public AS $$
    SELECT s.user_id, s.tenant_id, m.role FROM public.sessions s
    JOIN public.memberships m ON m.user_id = s.user_id AND m.tenant_id = s.tenant_id
    WHERE s.token_hash = p_token_hash AND s.expires_at > now()
$$;
REVOKE EXECUTE ON FUNCTION auth.resolve_session(bytea) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION auth.resolve_session(bytea) TO fa_app;
ALTER TABLE sessions DROP COLUMN last_seen_at;
"""


def upgrade() -> None:
    op.execute(UP)


def downgrade() -> None:
    op.execute(DOWN)
