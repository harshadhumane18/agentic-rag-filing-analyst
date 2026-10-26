"""Foundation: extensions, unprivileged app role, RLS context helpers.

Revision ID: 0001
"""

import os

import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    password = os.environ.get("FA_APP_DB_PASSWORD", "")
    if not password:
        raise RuntimeError("FA_APP_DB_PASSWORD must be set to create the fa_app role")

    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.execute("CREATE EXTENSION IF NOT EXISTS citext")

    # CREATE/ALTER ROLE cannot take bind parameters; build the statement server-side with
    # format(%L) so the password is quoted by Postgres, never by string concatenation.
    conn = op.get_bind()
    exists = conn.execute(sa.text("select 1 from pg_roles where rolname = 'fa_app'")).scalar()
    verb = "ALTER" if exists else "CREATE"
    stmt = conn.execute(
        sa.text(
            "select format('" + verb + " ROLE fa_app LOGIN NOSUPERUSER NOBYPASSRLS "
            "NOCREATEDB NOCREATEROLE PASSWORD %L', CAST(:pw AS text))"
        ),
        {"pw": password},
    ).scalar_one()
    conn.execute(sa.text(stmt))
    op.execute("GRANT USAGE ON SCHEMA public TO fa_app")

    # Fail-closed tenant/user context: unset or empty setting -> NULL -> policies match nothing.
    op.execute(
        "CREATE FUNCTION app_tenant_id() RETURNS uuid LANGUAGE sql STABLE AS "
        "$$ SELECT nullif(current_setting('app.tenant_id', true), '')::uuid $$"
    )
    op.execute(
        "CREATE FUNCTION app_user_id() RETURNS uuid LANGUAGE sql STABLE AS "
        "$$ SELECT nullif(current_setting('app.user_id', true), '')::uuid $$"
    )


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS app_user_id()")
    op.execute("DROP FUNCTION IF EXISTS app_tenant_id()")
    op.execute("REVOKE USAGE ON SCHEMA public FROM fa_app")
    op.execute("DROP OWNED BY fa_app")
    op.execute("DROP ROLE IF EXISTS fa_app")
