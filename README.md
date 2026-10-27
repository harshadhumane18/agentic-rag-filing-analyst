# Agentic RAG Filing Analyst

A research assistant for financial analysts that answers multi-step questions over **SEC filings**. It returns **verified, cited** answers, or says it can't answer.

It's built as a production-grade system:
- multi-team tenancy enforced by Postgres row-level security
- guardrails
- a measured eval suite
- resilient free-tier LLM routing
- full observability

> **Status:** M0 (foundations), M1 (ingestion + XBRL), M2 (evaluation), M3 (retrieval), M4 (agent, verified answers, streaming API, MCP) and M5 (web app) are built:
> - **M0:** tenancy and RLS, auth, the resilient LLM client, the one-command stack, CI
> - **M1:** SEC filings parsed into Item sections and structured tables, XBRL facts normalized to fiscal periods and versioned by filing, 3 chunking strategies with CPU (or opt-in GPU) embeddings, a Postgres job queue, team-private notes
>
> See the [roadmap](docs/superpowers/plans/2026-10-23-roadmap.md) for M2–M8.

## Retrieval benchmark (M3)

What each retrieval stage buys, on the v1 golden set (n=112 questions with gold evidence, k=10, CPU). The defaults follow a rule fixed before measuring (ADR-0008).

| Stage | hit@10 [95% CI] | p95 latency | Default |
|---|---|---:|:-:|
| Vector search only | 0.14 [0.09, 0.22] | 49 ms | |
| + company/year/section filters | **0.29** [0.22, 0.38] | 39 ms | ✅ |
| + keyword search (RRF) | 0.29 [0.22, 0.38] | 337 ms | |
| + MiniLM reranker | 0.31 [0.23, 0.40] | 1.2 s | |
| + bge-reranker-base | 0.38 [0.30, 0.48] | 6.8 s | (too slow on CPU) |
| + query rewriting (rules / LLM) | 0.30 [0.23, 0.39] | 1.3 s / 5.5 s | |

Metadata filters double recall at no latency cost. The stronger reranker is the next gain if a GPU makes it affordable. Full table: [benchmark report](docs/reports/eval/2026-10-27-retrieval-benchmark.md). Chunking choice: [ADR-0007](docs/adr/0007-chunking-strategy.md).

## Answer quality: naive → hybrid retrieval → agent

Full tier, 143 golden questions, same answer model for every column: a local 7B (`qwen2.5:7b-instruct`, GPU), because the production model's free daily quota was used up. Grading is code first, LLM judge second ([ADR-0006](docs/adr/0006-evaluation-design.md)).

| | Naive | Hybrid (M3) | **Agent (M4)** |
|---|---|---|---|
| Correct | 0.27 [0.21, 0.35] | 0.34 [0.26, 0.42] | **0.42 [0.34, 0.50]** |
| Numeric accuracy | 0.02 [0.01, 0.08] | 0.09 [0.04, 0.17] | **0.32 [0.23, 0.42]** |
| Faithfulness | 0.72 [0.60, 0.82] | 0.57 [0.44, 0.69] | **0.95 [0.86, 0.98]** |
| Comparisons correct | 0.00 | 0.00 | 0.33 |
| Cross-team leaks | 0 | 0 | 0 |

The agent's exact fact lookups, sandboxed calculations and claim verification are why numbers and faithfulness jump. Its weak spots are honest:
- **Calculations (0.07) with a 7B model.**
- **Narrative answers** trail hybrid, because unsupported prose is removed rather than shown.

Details: [agent vs baselines](docs/reports/eval/2026-10-27-agent-vs-baselines.md), [hybrid vs naive](docs/reports/eval/2026-10-27-hybrid-vs-naive.md).

## Security (M6)

Every guard is measured, not just present. Full numbers: [docs/reports/security.md](docs/reports/security.md) (`make security-report`).

| Check | Result |
|---|---|
| Cross-team and cross-user leak probes (API, agent, tools, MCP, memory) | **28 probes, 0 leaks**, with positive controls |
| Injection / advice / out-of-scope guards (in-sample) | 100% blocked (n = 35 / 30 / 35) |
| False positives on legitimate questions | 0 / 182 (95% CI 0–2.1%) |
| Held-out `deepset/prompt-injections` attacks | 98% blocked overall; the injection patterns alone catch 9.5% (the scope guard catches the rest) |
| Calculator sandbox | 22 escape expressions refused; container is non-root, read-only, no egress |

Other layers: retrieved text is escaped inside `<evidence>` wrappers, answers are PII-redacted and advice-checked on the way out, rate limits are per user and per team (429 + `Retry-After`), and private data only goes to providers that allow it.

## Use the app

```bash
make up            # db, api, worker, calculator sandbox, web; seeds demo teams and notes
make ollama-gpu    # optional: a local LLM on the GPU (free, private, used as a fallback)
open http://localhost:3000
```

Sign in as `ada@northwind.test` (Northwind admin) or `linus@contoso.test` (Contoso analyst) with `SEED_DEMO_PASSWORD` from `.env`; `mo@multi.test` belongs to both teams and gets a team picker. Then:
- **Chat:** ask about a covered company. The right-hand panel streams the agent's plan, tool calls and verification live; every `[n]` opens the exact passage or XBRL fact it came from.
- **Notes:** upload private team notes (company and year are suggested, then confirmed). Other teams never see them.
- **Team, Review:** members and API keys (for the MCP server at `/mcp`); the 20-answer human spot check.

`make e2e` runs a Playwright browser test of that flow against the running stack.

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
