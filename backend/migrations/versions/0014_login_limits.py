"""Login protection (M10 10.2): failed sign-ins per email and per IP, progressive lockout.

login_failures is owner-only (no app grant at all); the app reaches it through three definer
functions. Emails are stored as SHA-256 hashes, never in clear. The wait grows from the last
failure: 30 s after the 5th failure in 15 minutes, doubling up to 15 minutes; an IP that fails
30 times in 15 minutes (across any emails) waits a minute.

Revision ID: 0014
"""

from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None

UP = """
CREATE TABLE login_failures (
    id bigserial PRIMARY KEY,
    ip text NOT NULL,
    email_hash bytea NOT NULL,
    at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX login_failures_email_idx ON login_failures (email_hash, at);
CREATE INDEX login_failures_ip_idx ON login_failures (ip, at);
REVOKE ALL ON login_failures FROM PUBLIC;

CREATE FUNCTION auth.login_wait(p_ip text, p_email_hash bytea, p_email_max int, p_ip_max int)
RETURNS int
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE
    n_email int; last_email timestamptz; n_ip int; last_ip timestamptz;
    w_email double precision := 0; w_ip double precision := 0;
BEGIN
    SELECT count(*), max(at) INTO n_email, last_email FROM public.login_failures
    WHERE email_hash = p_email_hash AND at > now() - interval '15 minutes';
    SELECT count(*), max(at) INTO n_ip, last_ip FROM public.login_failures
    WHERE ip = p_ip AND at > now() - interval '15 minutes';
    IF n_email >= p_email_max THEN
        w_email := least(900, 30 * 2 ^ (n_email - p_email_max))
                   - extract(epoch FROM now() - last_email);
    END IF;
    IF n_ip >= p_ip_max THEN
        w_ip := 60 - extract(epoch FROM now() - last_ip);
    END IF;
    RETURN greatest(0, ceil(greatest(w_email, w_ip)))::int;
END $$;

CREATE FUNCTION auth.record_login_failure(p_ip text, p_email_hash bytea) RETURNS void
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
    INSERT INTO public.login_failures (ip, email_hash) VALUES (p_ip, p_email_hash);
    DELETE FROM public.login_failures WHERE at < now() - interval '1 day';
$$;

CREATE FUNCTION auth.clear_login_failures(p_email_hash bytea) RETURNS void
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
    DELETE FROM public.login_failures WHERE email_hash = p_email_hash;
$$;

REVOKE EXECUTE ON FUNCTION auth.login_wait(text, bytea, int, int),
    auth.record_login_failure(text, bytea), auth.clear_login_failures(bytea) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION auth.login_wait(text, bytea, int, int),
    auth.record_login_failure(text, bytea), auth.clear_login_failures(bytea) TO fa_app;
"""

DOWN = """
DROP FUNCTION auth.login_wait(text, bytea, int, int);
DROP FUNCTION auth.record_login_failure(text, bytea);
DROP FUNCTION auth.clear_login_failures(bytea);
DROP TABLE login_failures;
"""


def upgrade() -> None:
    op.execute(UP)


def downgrade() -> None:
    op.execute(DOWN)
