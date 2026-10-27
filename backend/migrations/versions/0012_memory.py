"""Memory (M7): explicit long-term memories and stored conversation summaries.

Both are private to one user inside one team (owner-only RLS, like conversations). Memories are
only ever written by the user's explicit action (POST /api/v1/memories); deleting one is a hard
delete. A summary covers the oldest `covered` messages of a conversation and is extended, never
recomputed, as more turns age out of the context budget.

Revision ID: 0012
"""

from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None

TABLES = ("memories", "conversation_summaries")

SQL = """
CREATE TABLE memories (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    content text NOT NULL CHECK (length(content) BETWEEN 1 AND 500),
    embedding vector(384) NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX memories_owner_idx ON memories (tenant_id, user_id, created_at DESC);

CREATE TABLE conversation_summaries (
    conversation_id uuid PRIMARY KEY REFERENCES conversations(id) ON DELETE CASCADE,
    tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    covered int NOT NULL CHECK (covered > 0),
    summary text NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now()
);
"""


def upgrade() -> None:
    op.execute(SQL)
    for t in TABLES:
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
        op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {t} TO fa_app")
        op.execute(
            f"CREATE POLICY owner_only ON {t} "
            "USING (tenant_id = app_tenant_id() AND user_id = app_user_id()) "
            "WITH CHECK (tenant_id = app_tenant_id() AND user_id = app_user_id())"
        )


def downgrade() -> None:
    op.execute("DROP TABLE conversation_summaries, memories")
