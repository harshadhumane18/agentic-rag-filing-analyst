# Agentic RAG Filing Analyst

A research assistant for financial analysts that answers multi-step questions over **SEC filings**. It returns **verified, cited** answers, or says it can't answer.

It's built as a production-grade system:
- multi-team tenancy enforced by Postgres row-level security
- guardrails
- a measured eval suite
- resilient free-tier LLM routing
- full observability

> **Status:** M0 (foundations) and M1 (ingestion + XBRL) are complete:
> - **M0:** tenancy and RLS, auth, the resilient LLM client, the one-command stack, CI
> - **M1:** SEC filings parsed into Item sections and structured tables, XBRL facts normalized to fiscal periods and versioned by filing, 3 chunking strategies with CPU (or opt-in GPU) embeddings, a Postgres job queue, team-private notes
>
> See the [roadmap](docs/superpowers/plans/2026-10-23-roadmap.md) for M2–M8.

## Quickstart

Requires Docker and `make`. For running tests outside Docker: Python 3.12 + [uv](https://docs.astral.sh/uv/).

```bash
cp .env.example .env    # replace every change-me-* value; set SEC_USER_AGENT="Name email"; add free LLM keys
make up                 # build; start Postgres, migrations, API and ingestion worker; seed demo teams,
                        # users and notes; ingest a 3-company sample (AAPL, JPM, WMT · FY2024)
make ingest-status      # job progress and corpus totals
make ingest-all         # full corpus: 32 companies × FY2022–FY2024 10-K/10-Q (+ amendments) + XBRL
curl localhost:8000/health/ready
```

Demo users (password = `SEED_DEMO_PASSWORD` from `.env`):

| User | Team(s) | Role |
|---|---|---|
| `ada@northwind.test` | Northwind Capital | admin |
| `alan@northwind.test` | Northwind Capital | analyst |
| `grace@contoso.test` | Contoso Research | admin |
| `linus@contoso.test` | Contoso Research | analyst |
| `mo@multi.test` | both (picks a team at login) | analyst |

API docs: <http://localhost:8000/docs>

## Development

```bash
make test                # full suite; Postgres runs in a throwaway testcontainer
make lint                # ruff format + lint, mypy (strict)
make ci                  # what CI runs
make record-llm-fixtures # record provider contract fixtures (needs keys in .env)
```

## Design

- [Design spec](docs/superpowers/specs/2026-10-23-agentic-rag-filing-analyst-design.md)
- ADRs:
  - [0001 pgvector](docs/adr/0001-pgvector-over-dedicated-vector-db.md)
  - [0002 RLS-first tenancy](docs/adr/0002-rls-first-tenancy.md)
  - [0003 LLM routing and fallback](docs/adr/0003-llm-routing-and-fallback.md)
  - [0004 Postgres job queue](docs/adr/0004-postgres-job-queue.md)
  - [0005 Filing parsing and fiscal normalization](docs/adr/0005-filing-parsing-and-fiscal-normalization.md)
- [M1 ingestion report](docs/reports/m1-ingestion.md)

## Repository status notes

- **CI** (`.github/workflows/ci.yml`) runs once this repo is pushed to GitHub.
- **Provider contract fixtures** for Groq and Gemini are recorded from real free-tier calls (`backend/tests/fixtures/llm`); re-record with `make record-llm-fixtures` when models change.
