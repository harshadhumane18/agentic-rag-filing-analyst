"""M1 review fixes: per-document strategy sets, one document per note, column-limited job
inserts for the API, and requeueing failed jobs.

Revision ID: 0007
"""

from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

SQL = """
ALTER TABLE documents
    ADD COLUMN strategies text[] NOT NULL DEFAULT '{fixed,section,section_tables}';
CREATE UNIQUE INDEX documents_note_uq ON documents (note_id) WHERE note_id IS NOT NULL;

-- the API may enqueue, but never set status/lease/attempt columns
REVOKE INSERT ON jobs FROM fa_app;
GRANT INSERT (kind, payload, idempotency_key, tenant_id, requested_by, max_attempts)
    ON jobs TO fa_app;

CREATE FUNCTION jobs.requeue_failed(p_kinds text[])
RETURNS int LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
    WITH u AS (UPDATE public.jobs SET status = 'queued', attempts = 0, run_after = now(),
                   error = NULL, updated_at = now()
               WHERE status = 'failed' AND kind = ANY(p_kinds) RETURNING 1)
    SELECT count(*)::int FROM u
$$;
REVOKE EXECUTE ON FUNCTION jobs.requeue_failed(text[]) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION jobs.requeue_failed(text[]) TO fa_worker;
"""


def upgrade() -> None:
    op.execute(SQL)


def downgrade() -> None:
    op.execute("""
    DROP FUNCTION jobs.requeue_failed(text[]);
    REVOKE INSERT (kind, payload, idempotency_key, tenant_id, requested_by, max_attempts)
        ON jobs FROM fa_app;
    GRANT INSERT ON jobs TO fa_app;
    DROP INDEX documents_note_uq;
    ALTER TABLE documents DROP COLUMN strategies;
    """)
