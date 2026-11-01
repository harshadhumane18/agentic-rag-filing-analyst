"""Login limits, revised after the M10 review.

- Atomic: auth.login_attempt locks the email hash and the IP (transaction-scoped advisory
  locks), decides the wait, and records the attempt before the password is checked; a success
  clears it. A burst of parallel guesses is now counted one by one (it used to all pass the check
  before any failure was recorded).
- Per place: the progressive lock is per (email, IP), so failures from one address can't lock the
  real user out from theirs; a much higher ceiling per email from anywhere still caps a
  distributed attack, and the per-IP ceiling stays.

Revision ID: 0019
"""

from alembic import op

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None

UP = """
DROP FUNCTION auth.login_wait(text, bytea, int, int);
DROP FUNCTION auth.record_login_failure(text, bytea);
DROP FUNCTION auth.clear_login_failures(bytea);

CREATE FUNCTION auth.login_attempt(
    p_ip text, p_email_hash bytea, p_pair_max int, p_email_max int, p_ip_max int
) RETURNS int
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE
    n_pair int; last_pair timestamptz; n_email int; last_email timestamptz;
    n_ip int; last_ip timestamptz; w double precision := 0;
BEGIN
    -- one decision at a time per email and per IP (always in this order: no deadlock)
    PERFORM pg_advisory_xact_lock(hashtextextended(encode(p_email_hash, 'hex'), 1));
    PERFORM pg_advisory_xact_lock(hashtextextended(p_ip, 2));
    SELECT count(*), max(at) INTO n_pair, last_pair FROM public.login_failures
    WHERE email_hash = p_email_hash AND ip = p_ip AND at > now() - interval '15 minutes';
    SELECT count(*), max(at) INTO n_email, last_email FROM public.login_failures
    WHERE email_hash = p_email_hash AND at > now() - interval '15 minutes';
    SELECT count(*), max(at) INTO n_ip, last_ip FROM public.login_failures
    WHERE ip = p_ip AND at > now() - interval '15 minutes';
    IF n_pair >= p_pair_max THEN
        w := greatest(w, least(900, 30 * 2 ^ (n_pair - p_pair_max))
                         - extract(epoch FROM now() - last_pair));
    END IF;
    IF n_email >= p_email_max THEN
        w := greatest(w, 60 - extract(epoch FROM now() - last_email));
    END IF;
    IF n_ip >= p_ip_max THEN
        w := greatest(w, 60 - extract(epoch FROM now() - last_ip));
    END IF;
    IF w <= 0 THEN  -- allowed: counted now, cleared again if the password is right
        INSERT INTO public.login_failures (ip, email_hash) VALUES (p_ip, p_email_hash);
        DELETE FROM public.login_failures WHERE at < now() - interval '1 day';
        RETURN 0;
    END IF;
    RETURN ceil(w)::int;
END $$;

CREATE FUNCTION auth.clear_login_failures(p_email_hash bytea, p_ip text) RETURNS void
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
    DELETE FROM public.login_failures WHERE email_hash = p_email_hash AND ip = p_ip;
$$;

REVOKE EXECUTE ON FUNCTION auth.login_attempt(text, bytea, int, int, int),
    auth.clear_login_failures(bytea, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION auth.login_attempt(text, bytea, int, int, int),
    auth.clear_login_failures(bytea, text) TO fa_app;
"""

DOWN = """
DROP FUNCTION auth.login_attempt(text, bytea, int, int, int);
DROP FUNCTION auth.clear_login_failures(bytea, text);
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


def upgrade() -> None:
    op.execute(UP)


def downgrade() -> None:
    op.execute(DOWN)
