"""Corpus: fa_worker role, public SEC tables, documents/chunks (public + team RLS), notes.

Revision ID: 0005
"""

import os

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

PUBLIC_TABLES = ("companies", "filings", "sections", "filing_tables", "xbrl_facts")

SCHEMA = """
CREATE TABLE companies (
    cik text PRIMARY KEY CHECK (cik ~ '^[0-9]{10}$'),
    ticker citext NOT NULL UNIQUE,
    name text NOT NULL,
    sector text NOT NULL,
    fiscal_year_end text NOT NULL CHECK (fiscal_year_end ~ '^[0-9]{4}$')
);
CREATE TABLE filings (
    accession text PRIMARY KEY,
    cik text NOT NULL REFERENCES companies(cik),
    form text NOT NULL,
    filing_date date NOT NULL,
    report_date date NOT NULL,
    fiscal_year int NOT NULL,
    fiscal_period text NOT NULL,
    primary_document text NOT NULL,
    is_amendment bool NOT NULL,
    source_url text NOT NULL,
    content_hash bytea NOT NULL,
    parser_version text NOT NULL,
    ingested_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX filings_cik_fy_idx ON filings (cik, fiscal_year, fiscal_period);
CREATE TABLE notes (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    created_by uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title text NOT NULL,
    filename text NOT NULL,
    mime text NOT NULL,
    company_cik text NOT NULL REFERENCES companies(cik),
    fiscal_year int,
    status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'ready', 'failed')),
    pii_redactions int NOT NULL DEFAULT 0,
    injection_flagged bool NOT NULL DEFAULT false,
    injection_reasons jsonb NOT NULL DEFAULT '[]',
    error text,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX notes_tenant_idx ON notes (tenant_id, created_at);
CREATE TABLE documents (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid REFERENCES tenants(id) ON DELETE CASCADE,
    source_kind text NOT NULL CHECK (source_kind IN ('filing', 'team_note')),
    filing_accession text REFERENCES filings(accession) ON DELETE CASCADE,
    note_id uuid REFERENCES notes(id) ON DELETE CASCADE,
    title text NOT NULL,
    company_cik text,
    fiscal_year int,
    fiscal_period text,
    form text,
    filed_date date,
    text text NOT NULL,
    content_hash bytea NOT NULL,
    parser_version text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK ((source_kind = 'team_note') = (tenant_id IS NOT NULL))
);
CREATE UNIQUE INDEX documents_filing_uq ON documents (source_kind, filing_accession)
    WHERE filing_accession IS NOT NULL;
CREATE TABLE sections (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    document_id uuid NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    key text NOT NULL,
    title text NOT NULL,
    ordinal int NOT NULL,
    char_start int NOT NULL,
    char_end int NOT NULL
);
CREATE INDEX sections_doc_idx ON sections (document_id);
CREATE TABLE filing_tables (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    document_id uuid NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    section_key text,
    ordinal int NOT NULL,
    caption text,
    scale bigint NOT NULL,
    unit text,
    grid jsonb NOT NULL,
    text_rendering text NOT NULL,
    char_start int NOT NULL,
    char_end int NOT NULL
);
CREATE INDEX filing_tables_doc_idx ON filing_tables (document_id);
CREATE TABLE chunks (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    document_id uuid NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    tenant_id uuid REFERENCES tenants(id) ON DELETE CASCADE,
    strategy text NOT NULL CHECK (strategy IN ('fixed', 'section', 'section_tables')),
    ordinal int NOT NULL,
    kind text NOT NULL CHECK (kind IN ('text', 'table', 'table_summary')),
    text text NOT NULL,
    embed_text text NOT NULL,
    char_start int NOT NULL,
    char_end int NOT NULL,
    section_key text,
    table_id uuid REFERENCES filing_tables(id) ON DELETE CASCADE,
    company_cik text,
    form text,
    fiscal_year int,
    fiscal_period text,
    filed_date date,
    source_kind text NOT NULL CHECK (source_kind IN ('filing', 'team_note')),
    embedding vector(384) NOT NULL,
    tsv tsvector GENERATED ALWAYS AS (to_tsvector('english', text)) STORED
);
CREATE INDEX chunks_embedding_hnsw ON chunks USING hnsw (embedding vector_cosine_ops);
CREATE INDEX chunks_tsv_gin ON chunks USING gin (tsv);
CREATE INDEX chunks_filter_idx ON chunks (strategy, company_cik, fiscal_year);
CREATE INDEX chunks_doc_idx ON chunks (document_id);
CREATE TABLE xbrl_facts (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    cik text NOT NULL REFERENCES companies(cik),
    taxonomy text NOT NULL,
    concept text NOT NULL,
    unit text NOT NULL,
    value numeric NOT NULL,
    period_start date,
    period_end date NOT NULL,
    duration_days int,
    fiscal_year int NOT NULL,
    fiscal_period text NOT NULL,
    form text NOT NULL,
    accession text NOT NULL,
    filed date NOT NULL,
    frame text,
    UNIQUE NULLS NOT DISTINCT (cik, taxonomy, concept, unit, period_start, period_end, accession)
);
CREATE INDEX xbrl_facts_lookup_idx ON xbrl_facts (cik, concept, fiscal_year, fiscal_period);
"""

# documents/chunks: everyone reads public rows + their own team's rows; writes only in the
# matching scope (public rows only with no tenant context, team rows only by that team).
MIXED_POLICIES = """
CREATE POLICY read_public_or_own ON {t} FOR SELECT
    USING (tenant_id IS NULL OR tenant_id = app_tenant_id());
CREATE POLICY insert_own_scope ON {t} FOR INSERT
    WITH CHECK (tenant_id IS NOT DISTINCT FROM app_tenant_id());
CREATE POLICY update_own_scope ON {t} FOR UPDATE
    USING (tenant_id IS NOT DISTINCT FROM app_tenant_id())
    WITH CHECK (tenant_id IS NOT DISTINCT FROM app_tenant_id());
CREATE POLICY delete_own_scope ON {t} FOR DELETE
    USING (tenant_id IS NOT DISTINCT FROM app_tenant_id());
"""

GRANTS = """
GRANT SELECT ON companies, filings, sections, filing_tables, xbrl_facts TO fa_app;
GRANT SELECT ON documents, chunks TO fa_app;
GRANT SELECT, INSERT, DELETE ON notes TO fa_app;
GRANT SELECT, INSERT, UPDATE, DELETE
    ON companies, filings, sections, filing_tables, xbrl_facts, documents, chunks TO fa_worker;
GRANT SELECT ON notes, tenants TO fa_worker;
GRANT UPDATE (status, pii_redactions, injection_flagged, injection_reasons, error)
    ON notes TO fa_worker;
GRANT USAGE ON SCHEMA public TO fa_worker;
"""


def upgrade() -> None:
    password = os.environ.get("FA_WORKER_DB_PASSWORD", "")
    if not password:
        raise RuntimeError("FA_WORKER_DB_PASSWORD must be set to create the fa_worker role")
    conn = op.get_bind()
    exists = conn.execute(sa.text("select 1 from pg_roles where rolname = 'fa_worker'")).scalar()
    verb = "ALTER" if exists else "CREATE"
    stmt = conn.execute(
        sa.text(
            "select format('" + verb + " ROLE fa_worker LOGIN NOSUPERUSER NOBYPASSRLS "
            "NOCREATEDB NOCREATEROLE PASSWORD %L', CAST(:pw AS text))"
        ),
        {"pw": password},
    ).scalar_one()
    conn.execute(sa.text(stmt))

    op.execute(SCHEMA)
    for t in ("documents", "chunks"):
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
        op.execute(MIXED_POLICIES.format(t=t))
    op.execute("ALTER TABLE notes ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE notes FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY tenant_isolation ON notes USING (tenant_id = app_tenant_id()) "
        "WITH CHECK (tenant_id = app_tenant_id())"
    )
    op.execute(GRANTS)


def downgrade() -> None:
    op.execute(
        "DROP TABLE chunks, filing_tables, sections, documents, notes, xbrl_facts, "
        "filings, companies CASCADE"
    )
    op.execute("REVOKE ALL ON tenants FROM fa_worker")
    op.execute("REVOKE USAGE ON SCHEMA public FROM fa_worker")
    op.execute("DROP OWNED BY fa_worker")
    op.execute("DROP ROLE IF EXISTS fa_worker")
