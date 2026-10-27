"""Agent: conversations, messages, run records, event log, approvals; LangGraph checkpoints.

Conversations, messages, runs and events are private to one user inside one team (RLS on tenant
AND user). Approvals are team-visible so an admin can decide an analyst's request. LangGraph's
checkpoint tables are created here, as the owner, so the app role never needs DDL: their schema
is LangGraph's own migration list, recorded as applied so `setup()` has nothing left to do.
Checkpoints hold run state (questions, evidence, possibly team notes), so they are RLS-protected
too: a checkpoint row is visible only when its thread_id is a run the current user owns, which
agent_runs' own RLS decides. The runner gives each run a connection carrying that user's
identity (session-level app.tenant_id / app.user_id).

Revision ID: 0009
"""

from alembic import op
from langgraph.checkpoint.postgres.base import BasePostgresSaver

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

USER_PRIVATE = ("conversations", "messages", "agent_runs", "agent_events", "agent_llm_responses")
CHECKPOINT_TABLES = ("checkpoints", "checkpoint_blobs", "checkpoint_writes")

SQL = """
ALTER TABLE companies ADD COLUMN fiscal_year_offset int NOT NULL DEFAULT 0
    CHECK (fiscal_year_offset BETWEEN -1 AND 1);

CREATE TABLE conversations (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title text NOT NULL CHECK (length(title) BETWEEN 1 AND 200),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX conversations_owner_idx ON conversations (tenant_id, user_id, updated_at DESC);

CREATE TABLE agent_runs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    conversation_id uuid REFERENCES conversations(id) ON DELETE SET NULL,
    question text NOT NULL,
    status text NOT NULL CHECK (status IN
        ('running', 'done', 'abstained', 'awaiting_approval', 'interrupted', 'failed')),
    steps_used int NOT NULL DEFAULT 0,
    tokens_in int NOT NULL DEFAULT 0,
    tokens_out int NOT NULL DEFAULT 0,
    cost_usd numeric(12, 6),
    latency_ms int,
    answer jsonb,
    error text,
    eval_mode boolean NOT NULL DEFAULT false,
    history jsonb NOT NULL DEFAULT '[]',  -- conversation turns the run started from (replay)
    created_at timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz
);
CREATE INDEX agent_runs_owner_idx ON agent_runs (tenant_id, user_id, created_at DESC);
CREATE INDEX agent_runs_status_idx ON agent_runs (status) WHERE status = 'running';

CREATE TABLE messages (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    conversation_id uuid NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    role text NOT NULL CHECK (role IN ('user', 'assistant')),
    content text NOT NULL,
    run_id uuid REFERENCES agent_runs(id) ON DELETE SET NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX messages_conversation_idx ON messages (conversation_id, created_at);

CREATE TABLE agent_events (
    run_id uuid NOT NULL REFERENCES agent_runs(id) ON DELETE CASCADE,
    seq int NOT NULL,
    tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    type text NOT NULL,
    payload jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (run_id, seq)
);

-- Every LLM response of a run, in order, keyed by request: deterministic replay (spec 8.3).
CREATE TABLE agent_llm_responses (
    run_id uuid NOT NULL REFERENCES agent_runs(id) ON DELETE CASCADE,
    n int NOT NULL,
    tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    key text NOT NULL,
    response jsonb NOT NULL,
    PRIMARY KEY (run_id, n)
);

CREATE TABLE approvals (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    run_id uuid REFERENCES agent_runs(id) ON DELETE SET NULL,
    requested_by uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    tool text NOT NULL,
    args jsonb NOT NULL,
    status text NOT NULL CHECK (status IN ('pending', 'approved', 'rejected')),
    decided_by uuid REFERENCES users(id) ON DELETE SET NULL,
    decided_at timestamptz,
    job_id uuid REFERENCES jobs(id) ON DELETE SET NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX approvals_pending_idx ON approvals (tenant_id, created_at) WHERE status = 'pending';

-- At API startup: runs left 'running' by a dead process become resumable ('interrupted').
-- Cross-tenant by nature, so a definer function with one narrow effect.
CREATE SCHEMA IF NOT EXISTS agent;
GRANT USAGE ON SCHEMA agent TO fa_app;
CREATE FUNCTION agent.sweep_interrupted(p_older_than interval)
RETURNS int LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
    WITH u AS (UPDATE public.agent_runs SET status = 'interrupted'
               WHERE status = 'running' AND created_at < now() - p_older_than RETURNING 1)
    SELECT count(*)::int FROM u
$$;
REVOKE EXECUTE ON FUNCTION agent.sweep_interrupted(interval) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION agent.sweep_interrupted(interval) TO fa_app;
"""


def upgrade() -> None:
    op.execute(SQL)
    for t in (*USER_PRIVATE, "approvals"):
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
        op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {t} TO fa_app")
    for t in USER_PRIVATE:
        op.execute(
            f"CREATE POLICY owner_only ON {t} "
            "USING (tenant_id = app_tenant_id() AND user_id = app_user_id()) "
            "WITH CHECK (tenant_id = app_tenant_id() AND user_id = app_user_id())"
        )
    op.execute(
        "CREATE POLICY tenant_isolation ON approvals USING (tenant_id = app_tenant_id()) "
        "WITH CHECK (tenant_id = app_tenant_id())"
    )
    # LangGraph's own schema, applied as the owner (CONCURRENTLY can't run in a transaction).
    for v, statement in enumerate(BasePostgresSaver.MIGRATIONS):
        op.execute(statement.replace("CONCURRENTLY ", ""))
        if v > 0:
            op.execute(f"INSERT INTO checkpoint_migrations (v) VALUES ({v})")  # noqa: S608 - int
    op.execute("INSERT INTO checkpoint_migrations (v) VALUES (0)")
    op.execute("GRANT SELECT ON checkpoint_migrations TO fa_app")
    for t in CHECKPOINT_TABLES:
        op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {t} TO fa_app")
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
        own_run = f"EXISTS (SELECT 1 FROM agent_runs r WHERE r.id::text = {t}.thread_id)"  # noqa: S608
        op.execute(f"CREATE POLICY run_owner ON {t} USING ({own_run}) WITH CHECK ({own_run})")


def downgrade() -> None:
    op.execute("DROP SCHEMA agent CASCADE")
    op.execute(f"DROP TABLE {', '.join(CHECKPOINT_TABLES)}, checkpoint_migrations")
    op.execute(
        "DROP TABLE approvals, agent_llm_responses, agent_events, messages, agent_runs, "
        "conversations"
    )
    op.execute("ALTER TABLE companies DROP COLUMN fiscal_year_offset")
