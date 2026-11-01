"""Capacity control (M11 11.2): how many runs are being driven right now, everywhere and for the
caller's team, so /ask can refuse politely before creating another. Counts live leases only: a
dead process's run (expired lease) doesn't hold capacity.

Revision ID: 0022
"""

from alembic import op

revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
    CREATE FUNCTION agent.active_runs() RETURNS TABLE (total int, team int)
    LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public AS $$
        SELECT count(*)::int, (count(*) FILTER (WHERE tenant_id = app_tenant_id()))::int
        FROM public.agent_runs WHERE status = 'running' AND lease_until > now()
    $$;
    REVOKE EXECUTE ON FUNCTION agent.active_runs() FROM PUBLIC;
    GRANT EXECUTE ON FUNCTION agent.active_runs() TO fa_app;
    """)


def downgrade() -> None:
    op.execute("DROP FUNCTION agent.active_runs()")
