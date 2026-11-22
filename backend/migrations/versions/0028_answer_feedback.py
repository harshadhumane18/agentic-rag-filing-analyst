"""Answer feedback (M12 12.7): thumbs up or down, a reason and a note on each answer.

- A user rates only their own runs (the run must be visible to them under agent_runs' RLS),
  once per run (a second vote replaces the first).
- Team admins read their team's ratings, and their review queue (agent.team_feedback) shows the
  question and the answer's opening that were rated: agent_runs is owner-only, so the queue is
  a definer that checks the caller is the team's admin.
- agent.feedback_export(team) is for the platform operator (fa_worker), turning thumbs-down
  answers into golden-set candidates for one named team; nothing exports them automatically.

Revision ID: 0028
"""

from alembic import op

revision = "0028"
down_revision = "0027"
branch_labels = None
depends_on = None

UP = """
CREATE TABLE answer_feedback (
    run_id uuid NOT NULL REFERENCES agent_runs(id) ON DELETE CASCADE,
    tenant_id uuid NOT NULL REFERENCES tenants(id),
    user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    rating text NOT NULL CHECK (rating IN ('up', 'down')),
    reason text CHECK (reason IN
        ('wrong_number', 'wrong_source', 'incomplete', 'not_relevant', 'other')),
    note text CHECK (length(note) <= 1000),
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (run_id, user_id)
);
CREATE INDEX answer_feedback_tenant_idx ON answer_feedback (tenant_id, rating, created_at DESC);
ALTER TABLE answer_feedback ENABLE ROW LEVEL SECURITY;
ALTER TABLE answer_feedback FORCE ROW LEVEL SECURITY;
CREATE POLICY own_votes ON answer_feedback
    USING (tenant_id = app_tenant_id() AND user_id = app_user_id())
    WITH CHECK (
        tenant_id = app_tenant_id() AND user_id = app_user_id()
        AND EXISTS (SELECT 1 FROM agent_runs r WHERE r.id = run_id)  -- own runs only (RLS)
    );
CREATE POLICY team_admin_reads ON answer_feedback FOR SELECT
    USING (tenant_id = app_tenant_id() AND auth.is_team_admin());
GRANT SELECT, INSERT, UPDATE ON answer_feedback TO fa_app;

CREATE FUNCTION agent.team_feedback(p_rating text, p_limit int)
RETURNS TABLE (run_id uuid, question text, answer text, rating text, reason text, note text,
               created_at timestamptz)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, public AS $$
BEGIN
    IF NOT auth.is_team_admin() THEN
        RAISE EXCEPTION 'not_team_admin' USING ERRCODE = '42501';
    END IF;
    RETURN QUERY
    SELECT f.run_id, r.question, left(r.answer->>'answer_markdown', 500), f.rating, f.reason,
           f.note, f.created_at
    FROM public.answer_feedback f JOIN public.agent_runs r ON r.id = f.run_id
    WHERE f.tenant_id = app_tenant_id() AND (p_rating IS NULL OR f.rating = p_rating)
    ORDER BY f.created_at DESC
    LIMIT least(greatest(p_limit, 1), 200);
END $$;

CREATE FUNCTION agent.feedback_export(p_team text)
RETURNS TABLE (run_id uuid, question text, answer jsonb, reason text, note text,
               created_at timestamptz)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public AS $$
    SELECT f.run_id, r.question, r.answer, f.reason, f.note, f.created_at
    FROM public.answer_feedback f
    JOIN public.agent_runs r ON r.id = f.run_id
    JOIN public.tenants t ON t.id = f.tenant_id
    WHERE t.slug = p_team AND f.rating = 'down'
    ORDER BY f.created_at
$$;

REVOKE EXECUTE ON FUNCTION agent.team_feedback(text, int), agent.feedback_export(text)
    FROM PUBLIC;
GRANT EXECUTE ON FUNCTION agent.team_feedback(text, int) TO fa_app;
GRANT USAGE ON SCHEMA agent TO fa_worker;
GRANT EXECUTE ON FUNCTION agent.feedback_export(text) TO fa_worker;
"""

DOWN = """
REVOKE USAGE ON SCHEMA agent FROM fa_worker;
DROP FUNCTION agent.feedback_export(text);
DROP FUNCTION agent.team_feedback(text, int);
DROP TABLE answer_feedback;
"""


def upgrade() -> None:
    op.execute(UP)


def downgrade() -> None:
    op.execute(DOWN)
