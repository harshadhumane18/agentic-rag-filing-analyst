"""Ownership and deletion (M10 10.5).

- Notes: any team member can see a team note, but only its author or a team admin can delete it
  (a restrictive DELETE policy on top of tenant isolation).
- Deleting a conversation deletes its runs (the FK was ON DELETE SET NULL, which left questions,
  events and recorded LLM responses behind), and deleting a run deletes its LangGraph
  checkpoints (keyed by thread_id = run id, so no FK can do it).

Revision ID: 0015
"""

from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None

UP = """
CREATE FUNCTION auth.is_team_admin() RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public AS $$
    SELECT EXISTS (SELECT 1 FROM public.memberships
                   WHERE tenant_id = app_tenant_id() AND user_id = app_user_id() AND role = 'admin')
$$;
REVOKE EXECUTE ON FUNCTION auth.is_team_admin() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION auth.is_team_admin() TO fa_app;

CREATE POLICY notes_delete_own ON notes AS RESTRICTIVE FOR DELETE
    USING (created_by = app_user_id() OR auth.is_team_admin());

ALTER TABLE agent_runs DROP CONSTRAINT agent_runs_conversation_id_fkey;
ALTER TABLE agent_runs ADD CONSTRAINT agent_runs_conversation_id_fkey
    FOREIGN KEY (conversation_id) REFERENCES conversations(id) ON DELETE CASCADE;

CREATE FUNCTION auth.delete_run_checkpoints() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
BEGIN
    DELETE FROM public.checkpoint_writes WHERE thread_id = OLD.id::text;
    DELETE FROM public.checkpoint_blobs WHERE thread_id = OLD.id::text;
    DELETE FROM public.checkpoints WHERE thread_id = OLD.id::text;
    RETURN OLD;
END $$;
REVOKE EXECUTE ON FUNCTION auth.delete_run_checkpoints() FROM PUBLIC;
-- BEFORE: the checkpoint tables' RLS shows a thread only while its run exists and is owned by
-- the caller, so after the run row is gone its checkpoints would be invisible to this delete
CREATE TRIGGER agent_runs_delete_checkpoints BEFORE DELETE ON agent_runs
    FOR EACH ROW EXECUTE FUNCTION auth.delete_run_checkpoints();
"""

DOWN = """
DROP TRIGGER agent_runs_delete_checkpoints ON agent_runs;
DROP FUNCTION auth.delete_run_checkpoints();
ALTER TABLE agent_runs DROP CONSTRAINT agent_runs_conversation_id_fkey;
ALTER TABLE agent_runs ADD CONSTRAINT agent_runs_conversation_id_fkey
    FOREIGN KEY (conversation_id) REFERENCES conversations(id) ON DELETE SET NULL;
DROP POLICY notes_delete_own ON notes;
DROP FUNCTION auth.is_team_admin();
"""


def upgrade() -> None:
    op.execute(UP)


def downgrade() -> None:
    op.execute(DOWN)
