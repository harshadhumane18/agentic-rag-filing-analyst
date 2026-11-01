"""LLM provider kill switch (M11 11.5): an operator turns a provider off without a restart.

Every API and worker process reads this table (with a 10 s cache) and skips a disabled provider
as if it had no API key. It is global configuration, not tenant data: the app roles only read it;
an operator changes it with SQL as the owner (see docs/hardening.md):

    INSERT INTO llm_provider_switches (provider, disabled, reason)
    VALUES ('groq', true, 'quota exhausted')
    ON CONFLICT (provider) DO UPDATE SET disabled = excluded.disabled,
        reason = excluded.reason, updated_at = now();

Revision ID: 0023
"""

from alembic import op

revision = "0023"
down_revision = "0022"
branch_labels = None
depends_on = None

UP = """
CREATE TABLE llm_provider_switches (
    provider text PRIMARY KEY,
    disabled boolean NOT NULL DEFAULT true,
    reason text,
    updated_at timestamptz NOT NULL DEFAULT now()
);
GRANT SELECT ON llm_provider_switches TO fa_app, fa_worker;
"""

DOWN = "DROP TABLE llm_provider_switches;"


def upgrade() -> None:
    op.execute(UP)


def downgrade() -> None:
    op.execute(DOWN)
