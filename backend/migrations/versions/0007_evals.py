"""Evaluation storage: runs, per-question results, human labels (system data, no tenant).

Revision ID: 0007
"""

from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

SQL = """
CREATE TABLE eval_runs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tier text NOT NULL CHECK (tier IN ('retrieval', 'smoke', 'full')),
    pipeline text NOT NULL,
    config_hash text NOT NULL,
    config jsonb NOT NULL,
    golden_version text NOT NULL,
    golden_hash text NOT NULL,
    pins jsonb NOT NULL DEFAULT '{}',
    status text NOT NULL CHECK (status IN ('running', 'done', 'aborted')),
    started_at timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz,
    summary jsonb
);
CREATE TABLE eval_results (
    run_id uuid NOT NULL REFERENCES eval_runs(id) ON DELETE CASCADE,
    question_id text NOT NULL,
    status text NOT NULL CHECK (status IN ('scored', 'provider_unavailable', 'error')),
    output jsonb NOT NULL DEFAULT '{}',
    scores jsonb NOT NULL DEFAULT '{}',
    judge jsonb,
    latency_ms int,
    tokens int,
    cost_usd numeric(12, 6),
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (run_id, question_id)
);
CREATE TABLE human_labels (
    run_id uuid NOT NULL REFERENCES eval_runs(id) ON DELETE CASCADE,
    question_id text NOT NULL,
    label text NOT NULL CHECK (label IN ('correct', 'wrong')),
    labeler uuid REFERENCES users(id) ON DELETE SET NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (run_id, question_id)
);
GRANT SELECT, INSERT, UPDATE, DELETE ON eval_runs, eval_results, human_labels TO fa_worker;
GRANT SELECT ON eval_runs, eval_results, human_labels TO fa_app;
GRANT INSERT ON human_labels TO fa_app;
"""


def upgrade() -> None:
    op.execute(SQL)


def downgrade() -> None:
    op.execute("DROP TABLE human_labels, eval_results, eval_runs")
