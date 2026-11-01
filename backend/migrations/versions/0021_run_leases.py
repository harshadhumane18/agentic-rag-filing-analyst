"""Durable run execution (M11 11.1): runs are claimable work with a lease.

A run is driven by whichever API process holds its lease (owner_id, lease_until), renewed by a
heartbeat. A process that dies stops renewing; once the lease expires, any process's executor
claims the run (FOR UPDATE SKIP LOCKED) and continues it from its last checkpoint. A graceful
shutdown releases its runs as 'queued' so another process picks them up at once.

Automatic pickup is bounded to recent runs (p_max_age): an old orphan stays 'interrupted' and is
resumed by its user, not silently re-run (and re-billed) on the next deploy. Runs waiting for an
approval are never picked up automatically. The claim functions are definers because a process
claims runs of every user; they take no input beyond ids, so they can't widen what a caller sees.

Revision ID: 0021
"""

from alembic import op

revision = "0021"
down_revision = "0020"
branch_labels = None
depends_on = None

UP = """
ALTER TABLE agent_runs
    ADD COLUMN owner_id text,
    ADD COLUMN lease_until timestamptz,
    ADD COLUMN heartbeat_at timestamptz;
ALTER TABLE agent_runs DROP CONSTRAINT agent_runs_status_check;
ALTER TABLE agent_runs ADD CONSTRAINT agent_runs_status_check CHECK (status IN
    ('queued', 'running', 'done', 'abstained', 'awaiting_approval', 'interrupted', 'failed'));
CREATE INDEX agent_runs_claimable_idx ON agent_runs (created_at)
    WHERE status IN ('queued', 'running', 'interrupted');

-- A specific run, for the request that created or resumes it: free, expired or already ours.
CREATE FUNCTION agent.claim_run(p_run uuid, p_owner text, p_lease_s int) RETURNS boolean
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
    WITH c AS (
        UPDATE public.agent_runs SET status = 'running', owner_id = p_owner,
            lease_until = now() + make_interval(secs => p_lease_s), heartbeat_at = now()
        WHERE id = p_run
          AND status IN ('queued', 'running', 'interrupted', 'awaiting_approval')
          AND (owner_id IS NULL OR owner_id = p_owner OR lease_until IS NULL
               OR lease_until < now())
        RETURNING 1
    )
    SELECT EXISTS (SELECT 1 FROM c)
$$;

-- The oldest recent orphan or queued run, for an executor with no client attached.
CREATE FUNCTION agent.claim_next_run(p_owner text, p_lease_s int, p_max_age interval)
RETURNS TABLE (id uuid, tenant_id uuid, user_id uuid, role text, eval_mode boolean)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE v_id uuid;
BEGIN
    SELECT r.id INTO v_id FROM public.agent_runs r
    WHERE r.created_at > now() - p_max_age
      AND (r.status = 'queued'
           OR (r.status IN ('running', 'interrupted')
               AND (r.lease_until IS NULL OR r.lease_until < now())))
    ORDER BY r.created_at
    FOR UPDATE SKIP LOCKED
    LIMIT 1;
    IF v_id IS NULL THEN
        RETURN;
    END IF;
    UPDATE public.agent_runs SET status = 'running', owner_id = p_owner,
        lease_until = now() + make_interval(secs => p_lease_s), heartbeat_at = now()
    WHERE agent_runs.id = v_id;
    RETURN QUERY
    SELECT r.id, r.tenant_id, r.user_id, coalesce(m.role, 'analyst'), r.eval_mode
    FROM public.agent_runs r
    LEFT JOIN public.memberships m ON m.user_id = r.user_id AND m.tenant_id = r.tenant_id
    WHERE r.id = v_id;
END $$;

CREATE FUNCTION agent.heartbeat_run(p_run uuid, p_owner text, p_lease_s int) RETURNS boolean
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
    WITH h AS (
        UPDATE public.agent_runs SET lease_until = now() + make_interval(secs => p_lease_s),
            heartbeat_at = now()
        WHERE id = p_run AND owner_id = p_owner AND status = 'running'
        RETURNING 1
    )
    SELECT EXISTS (SELECT 1 FROM h)
$$;

-- Give a run up: a final status clears the lease; 'queued' hands it to the next executor.
CREATE FUNCTION agent.release_run(p_run uuid, p_owner text, p_status text) RETURNS void
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
    UPDATE public.agent_runs SET owner_id = NULL, lease_until = NULL,
        status = CASE WHEN p_status = 'keep' THEN status ELSE p_status END
    WHERE id = p_run AND owner_id = p_owner;
$$;

-- Old orphans (past the automatic-pickup window) wait for their user, as before.
CREATE FUNCTION agent.park_old_orphans(p_max_age interval) RETURNS int
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
    WITH p AS (
        UPDATE public.agent_runs SET status = 'interrupted', owner_id = NULL, lease_until = NULL
        WHERE status IN ('queued', 'running') AND created_at <= now() - p_max_age
          AND (lease_until IS NULL OR lease_until < now())
        RETURNING 1
    )
    SELECT count(*)::int FROM p
$$;

REVOKE EXECUTE ON FUNCTION agent.claim_run(uuid, text, int),
    agent.claim_next_run(text, int, interval), agent.heartbeat_run(uuid, text, int),
    agent.release_run(uuid, text, text), agent.park_old_orphans(interval) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION agent.claim_run(uuid, text, int),
    agent.claim_next_run(text, int, interval), agent.heartbeat_run(uuid, text, int),
    agent.release_run(uuid, text, text), agent.park_old_orphans(interval) TO fa_app;
"""

DOWN = """
DROP FUNCTION agent.park_old_orphans(interval);
DROP FUNCTION agent.release_run(uuid, text, text);
DROP FUNCTION agent.heartbeat_run(uuid, text, int);
DROP FUNCTION agent.claim_next_run(text, int, interval);
DROP FUNCTION agent.claim_run(uuid, text, int);
DROP INDEX agent_runs_claimable_idx;
UPDATE agent_runs SET status = 'interrupted' WHERE status = 'queued';
ALTER TABLE agent_runs DROP CONSTRAINT agent_runs_status_check;
ALTER TABLE agent_runs ADD CONSTRAINT agent_runs_status_check CHECK (status IN
    ('running', 'done', 'abstained', 'awaiting_approval', 'interrupted', 'failed'));
ALTER TABLE agent_runs DROP COLUMN owner_id, DROP COLUMN lease_until, DROP COLUMN heartbeat_at;
"""


def upgrade() -> None:
    op.execute(UP)


def downgrade() -> None:
    op.execute(DOWN)
