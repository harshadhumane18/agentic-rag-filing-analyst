"""The prompt version a run was answered with (M11 11.9): agent.prompts.prompt_version(), a
hash over the system prompts, output schemas and tool specs. Old answers stay attributable
after a prompt change, and evals can compare like with like.

Revision ID: 0025
"""

from alembic import op

revision = "0025"
down_revision = "0024"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE agent_runs ADD COLUMN prompt_version text")


def downgrade() -> None:
    op.execute("ALTER TABLE agent_runs DROP COLUMN prompt_version")
