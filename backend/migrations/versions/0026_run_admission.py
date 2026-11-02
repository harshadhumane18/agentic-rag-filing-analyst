"""Atomic run admission (M11, found by the load test): the capacity check and the run's insert
happen in one transaction, one admission at a time.

The /ask pre-check (agent.active_runs) counted live leases, and the run was created after it:
30 simultaneous questions all passed a cap of 8 (20 were admitted). agent.admit_run takes a
transaction-scoped advisory lock, counts runs that are being driven or are queued to be, and
returns a verdict; the caller inserts its run in the same transaction, so the next admission
sees it. active_runs counts queued runs too now, so the pre-check agrees.

Revision ID: 0026
"""

from alembic import op

revision = "0026"
down_revision = "0025"
branch_labels = None
depends_on = None

LIVE = """(status = 'running' AND lease_until > now())
        OR (status = 'queued' AND created_at > now() - interval '1 hour')"""

UP = f"""
CREATE FUNCTION agent.admit_run(p_total int, p_team int) RETURNS text
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE n_total int; n_team int;
BEGIN
    PERFORM pg_advisory_xact_lock(hashtextextended('agent.admit_run', 0));
    SELECT count(*), count(*) FILTER (WHERE tenant_id = app_tenant_id())
    INTO n_total, n_team FROM public.agent_runs WHERE {LIVE};
    IF n_total >= p_total THEN
        RETURN 'capacity';
    END IF;
    IF n_team >= p_team THEN
        RETURN 'team_capacity';
    END IF;
    RETURN NULL;
END $$;
REVOKE EXECUTE ON FUNCTION agent.admit_run(int, int) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION agent.admit_run(int, int) TO fa_app;

CREATE OR REPLACE FUNCTION agent.active_runs() RETURNS TABLE (total int, team int)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public AS $$
    SELECT count(*)::int, (count(*) FILTER (WHERE tenant_id = app_tenant_id()))::int
    FROM public.agent_runs WHERE {LIVE}
$$;
"""  # noqa: S608 - composed from constants

DOWN = """
DROP FUNCTION agent.admit_run(int, int);
CREATE OR REPLACE FUNCTION agent.active_runs() RETURNS TABLE (total int, team int)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public AS $$
    SELECT count(*)::int, (count(*) FILTER (WHERE tenant_id = app_tenant_id()))::int
    FROM public.agent_runs WHERE status = 'running' AND lease_until > now()
$$;
"""


def upgrade() -> None:
    op.execute(UP)


def downgrade() -> None:
    op.execute(DOWN)
