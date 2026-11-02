"""Role timeouts (M11 11.6): a stuck query or a forgotten transaction can't hold a connection
(and its locks) forever.

- fa_app (requests, agent runs): statements end after 15 s, an idle transaction after 30 s,
  a lock wait after 5 s.
- fa_worker (ingestion, evals): statements may take 5 minutes (bulk writes); the same idle and
  lock limits.

Set per database (ALTER ROLE ... IN DATABASE), because roles are cluster-wide and a test or
second database on the same server must not inherit them by accident. They apply to new
connections; the API and worker pick them up on their next connect.

Revision ID: 0024
"""

from alembic import op

revision = "0024"
down_revision = "0023"
branch_labels = None
depends_on = None

SETTINGS = {
    "fa_app": {
        "statement_timeout": "15s",
        "idle_in_transaction_session_timeout": "30s",
        "lock_timeout": "5s",
    },
    "fa_worker": {
        "statement_timeout": "5min",
        "idle_in_transaction_session_timeout": "30s",
        "lock_timeout": "5s",
    },
}


def _each(stmt: str) -> str:
    lines = [
        stmt.format(role=role, name=name, value=value)
        for role, values in SETTINGS.items()
        for name, value in values.items()
    ]
    return "DO $$ BEGIN\n" + "\n".join(lines) + "\nEND $$;"


def upgrade() -> None:
    op.execute(
        _each(
            "EXECUTE format('ALTER ROLE {role} IN DATABASE %I SET {name} = %L', "
            "current_database(), '{value}');"
        )
    )


def downgrade() -> None:
    op.execute(
        _each(
            "EXECUTE format('ALTER ROLE {role} IN DATABASE %I RESET {name}', current_database());"
        )
    )
