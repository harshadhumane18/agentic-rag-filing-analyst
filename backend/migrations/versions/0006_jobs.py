"""Postgres job queue (SKIP LOCKED) with leases; state changes only via jobs.* functions.

Revision ID: 0006
"""

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

SQL = """
CREATE TABLE jobs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    kind text NOT NULL,
    payload jsonb NOT NULL DEFAULT '{}',
    status text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'running', 'done', 'failed')),
    attempts int NOT NULL DEFAULT 0,
    max_attempts int NOT NULL DEFAULT 5 CHECK (max_attempts >= 1),
    run_after timestamptz NOT NULL DEFAULT now(),
    locked_by text,
    lease_until timestamptz,
    progress jsonb NOT NULL DEFAULT '{}',
    error text,
    idempotency_key text NOT NULL UNIQUE,
    tenant_id uuid REFERENCES tenants(id) ON DELETE CASCADE,
    requested_by uuid REFERENCES users(id) ON DELETE SET NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX jobs_claim_idx ON jobs (status, run_after, created_at) WHERE status = 'queued';
CREATE INDEX jobs_tenant_idx ON jobs (tenant_id, created_at);
ALTER TABLE jobs ENABLE ROW LEVEL SECURITY;
ALTER TABLE jobs FORCE ROW LEVEL SECURITY;
CREATE POLICY read_public_or_own ON jobs FOR SELECT
    USING (tenant_id IS NULL OR tenant_id = app_tenant_id());
CREATE POLICY insert_own_scope ON jobs FOR INSERT
    WITH CHECK (tenant_id IS NOT DISTINCT FROM app_tenant_id());
GRANT SELECT, INSERT ON jobs TO fa_app, fa_worker;

CREATE SCHEMA jobs;
REVOKE ALL ON SCHEMA jobs FROM PUBLIC;
GRANT USAGE ON SCHEMA jobs TO fa_worker;

CREATE FUNCTION jobs.claim(p_worker text, p_kinds text[], p_lease_s int)
RETURNS SETOF public.jobs LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
    UPDATE public.jobs j SET status = 'running', attempts = j.attempts + 1, locked_by = p_worker,
        lease_until = now() + make_interval(secs => p_lease_s), updated_at = now()
    WHERE j.id = (SELECT id FROM public.jobs WHERE status = 'queued' AND run_after <= now()
                  AND kind = ANY(p_kinds) ORDER BY created_at FOR UPDATE SKIP LOCKED LIMIT 1)
    RETURNING j.*
$$;

CREATE FUNCTION jobs.heartbeat(p_id uuid, p_worker text, p_lease_s int, p_progress jsonb)
RETURNS bool LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
    WITH u AS (UPDATE public.jobs SET lease_until = now() + make_interval(secs => p_lease_s),
                   progress = coalesce(p_progress, progress), updated_at = now()
               WHERE id = p_id AND status = 'running' AND locked_by = p_worker RETURNING 1)
    SELECT EXISTS (SELECT 1 FROM u)
$$;

CREATE FUNCTION jobs.complete(p_id uuid, p_worker text)
RETURNS bool LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
    WITH u AS (UPDATE public.jobs SET status = 'done', locked_by = NULL, lease_until = NULL,
                   error = NULL, updated_at = now()
               WHERE id = p_id AND status = 'running' AND locked_by = p_worker RETURNING 1)
    SELECT EXISTS (SELECT 1 FROM u)
$$;

CREATE FUNCTION jobs.fail(p_id uuid, p_worker text, p_error text, p_retry_in_s int)
RETURNS text LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
    UPDATE public.jobs SET
        status = CASE WHEN attempts < max_attempts THEN 'queued' ELSE 'failed' END,
        run_after = now() + make_interval(secs => p_retry_in_s),
        error = left(p_error, 2000), locked_by = NULL, lease_until = NULL, updated_at = now()
    WHERE id = p_id AND status = 'running' AND locked_by = p_worker
    RETURNING status
$$;

CREATE FUNCTION jobs.release(p_id uuid, p_worker text)
RETURNS bool LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
    WITH u AS (UPDATE public.jobs SET status = 'queued', locked_by = NULL, lease_until = NULL,
                   updated_at = now()
               WHERE id = p_id AND status = 'running' AND locked_by = p_worker RETURNING 1)
    SELECT EXISTS (SELECT 1 FROM u)
$$;

CREATE FUNCTION jobs.reap()
RETURNS int LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
    WITH u AS (UPDATE public.jobs SET
                   status = CASE WHEN attempts < max_attempts THEN 'queued' ELSE 'failed' END,
                   error = coalesce(error, 'lease expired'), locked_by = NULL, lease_until = NULL,
                   updated_at = now()
               WHERE status = 'running' AND lease_until < now() RETURNING 1)
    SELECT count(*)::int FROM u
$$;

REVOKE EXECUTE ON ALL FUNCTIONS IN SCHEMA jobs FROM PUBLIC;
GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA jobs TO fa_worker;
"""


def upgrade() -> None:
    op.execute(SQL)


def downgrade() -> None:
    op.execute("DROP SCHEMA jobs CASCADE")
    op.execute("DROP TABLE jobs")
