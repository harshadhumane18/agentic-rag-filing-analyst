"""Per-user and per-team rate limits (spec 11.1): fixed-window counters in Postgres, so limits
hold across API processes.

The counters hold no tenant data and are reachable only through the definer function, which
derives both keys from the caller's own identity (app.user_id / app.tenant_id): a caller can't
spend someone else's allowance.

Revision ID: 0011
"""

from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None

SQL = """
CREATE TABLE rate_limits (
    key text NOT NULL,
    window_start timestamptz NOT NULL,
    count int NOT NULL,
    PRIMARY KEY (key, window_start)
);
REVOKE ALL ON rate_limits FROM PUBLIC;

CREATE FUNCTION auth.hit_rate_limit(p_scope text, p_per_user int, p_per_team int, p_window_s int)
RETURNS int LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE
    v_start timestamptz := to_timestamp(floor(extract(epoch FROM now()) / p_window_s) * p_window_s);
    v_user int;
    v_team int;
BEGIN
    IF app_user_id() IS NULL OR app_tenant_id() IS NULL THEN
        RAISE EXCEPTION 'rate limits need a signed-in caller' USING ERRCODE = '42501';
    END IF;
    INSERT INTO public.rate_limits AS r (key, window_start, count)
    VALUES (p_scope || ':user:' || app_user_id(), v_start, 1)
    ON CONFLICT (key, window_start) DO UPDATE SET count = r.count + 1 RETURNING count INTO v_user;
    INSERT INTO public.rate_limits AS r (key, window_start, count)
    VALUES (p_scope || ':team:' || app_tenant_id(), v_start, 1)
    ON CONFLICT (key, window_start) DO UPDATE SET count = r.count + 1 RETURNING count INTO v_team;
    DELETE FROM public.rate_limits WHERE window_start < now() - interval '1 hour';
    IF v_user > p_per_user OR v_team > p_per_team THEN
        RETURN greatest(1, ceil(extract(epoch FROM
            v_start + make_interval(secs => p_window_s) - now())))::int;
    END IF;
    RETURN 0;
END $$;
REVOKE EXECUTE ON FUNCTION auth.hit_rate_limit(text, int, int, int) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION auth.hit_rate_limit(text, int, int, int) TO fa_app;
"""


def upgrade() -> None:
    op.execute(SQL)


def downgrade() -> None:
    op.execute("DROP FUNCTION auth.hit_rate_limit(text, int, int, int)")
    op.execute("DROP TABLE rate_limits")
