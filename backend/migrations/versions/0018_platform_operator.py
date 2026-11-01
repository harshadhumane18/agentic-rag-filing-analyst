"""Platform operators (M10 10.9): eval runs and their human-review labels span every team's
questions, so reviewing them needs an explicit operator flag, not just being some team's admin.

Revision ID: 0018
"""

from alembic import op

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE users ADD COLUMN platform_operator boolean NOT NULL DEFAULT false;"
        "GRANT SELECT (platform_operator) ON users TO fa_app;"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE users DROP COLUMN platform_operator")
