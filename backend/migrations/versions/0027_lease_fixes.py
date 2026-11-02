"""Lease fixes from the M11 review.

- release_run never overwrites a final status: a drain that raced a run's finish used to hand
  a 'done' run back as 'queued', and another process ran it again. Only a run still 'running'
  takes the new status now.
- claim_run is limited to the caller's team (app_tenant_id()): it is called for a resume, on
  the user's behalf, and used to accept any run id. The executor's cross-team pickup is
  claim_next_run, unchanged.

Revision ID: 0027
"""

from alembic import op

revision = "0027"
down_revision = "0026"
branch_labels = None
depends_on = None

CLAIM = """
CREATE OR REPLACE FUNCTION agent.claim_run(p_run uuid, p_owner text, p_lease_s int) RETURNS boolean
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
    WITH c AS (
        UPDATE public.agent_runs SET status = 'running', owner_id = p_owner,
            lease_until = now() + make_interval(secs => p_lease_s), heartbeat_at = now()
        WHERE id = p_run {tenant}
          AND status IN ('queued', 'running', 'interrupted', 'awaiting_approval')
          AND (owner_id IS NULL OR owner_id = p_owner OR lease_until IS NULL
               OR lease_until < now())
        RETURNING 1
    )
    SELECT EXISTS (SELECT 1 FROM c)
$$;
"""

RELEASE = """
CREATE OR REPLACE FUNCTION agent.release_run(p_run uuid, p_owner text, p_status text)
RETURNS void
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
    UPDATE public.agent_runs SET owner_id = NULL, lease_until = NULL,
        status = CASE WHEN p_status = 'keep' {guard} THEN status ELSE p_status END
    WHERE id = p_run AND owner_id = p_owner;
$$;
"""


def upgrade() -> None:
    op.execute(CLAIM.format(tenant="AND tenant_id = app_tenant_id()"))
    op.execute(RELEASE.format(guard="OR status <> 'running'"))


def downgrade() -> None:
    op.execute(CLAIM.format(tenant=""))
    op.execute(RELEASE.format(guard=""))
