"""LLM response cache (PUBLIC data only, no RLS) and per-call accounting (RLS).

Revision ID: 0003
"""

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
    CREATE TABLE llm_cache (
        key text PRIMARY KEY,
        provider text NOT NULL,
        model text NOT NULL,
        response jsonb NOT NULL,
        created_at timestamptz NOT NULL DEFAULT now()
    );
    GRANT SELECT, INSERT ON llm_cache TO fa_app;

    -- Metadata only: never prompt or response content.
    CREATE TABLE llm_calls (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        request_id text,
        tenant_id uuid REFERENCES tenants(id) ON DELETE CASCADE,
        role text NOT NULL,
        provider text NOT NULL,
        model text NOT NULL,
        data_class text NOT NULL CHECK (data_class IN ('public', 'private')),
        status text NOT NULL CHECK (status IN ('ok', 'error', 'cache_hit')),
        error_kind text,
        attempt int NOT NULL,
        input_tokens int,
        output_tokens int,
        latency_ms int NOT NULL,
        cost_usd numeric(12, 6),
        created_at timestamptz NOT NULL DEFAULT now()
    );
    CREATE INDEX llm_calls_tenant_created_idx ON llm_calls (tenant_id, created_at);
    ALTER TABLE llm_calls ENABLE ROW LEVEL SECURITY;
    ALTER TABLE llm_calls FORCE ROW LEVEL SECURITY;
    -- System/eval calls (no tenant) are visible only with no tenant context.
    CREATE POLICY tenant_isolation ON llm_calls
        USING (tenant_id IS NOT DISTINCT FROM app_tenant_id())
        WITH CHECK (tenant_id IS NOT DISTINCT FROM app_tenant_id());
    GRANT SELECT, INSERT ON llm_calls TO fa_app;
    """)


def downgrade() -> None:
    op.execute("DROP TABLE llm_calls, llm_cache")
