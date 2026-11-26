# Agentic RAG Filing Analyst

A research assistant for financial analysts. It answers multi-step questions over **SEC filings** (10-K and 10-Q text, tables and XBRL facts) for 32 US companies, and over a team's **private notes**. Each answer is drafted as claims that cite their evidence; a verifier checks every claim against that evidence and removes what it can't support, so the app declines rather than show an unverified figure. A portfolio project that runs on free tiers.

## Key results

Measured on the held-out **test** split of the golden set (v2), with the agent answering on NVIDIA Nemotron 3 Ultra
(run `137443fa-8a24-42a4-b090-4dae5a2a78f1`).

| Metric | Test result [95% CI] | n |
|---|---|---|
| Correct overall | 0.81 [0.76, 0.84] | 388 |
| Accuracy when answered | 0.99 [0.97, 1.00] | 280 |
| Faithfulness | 0.99 [0.95, 1.00] | 119 |
| Numeric accuracy | 0.82 [0.77, 0.86] | 333 |
| Calculation correct | 0.86 [0.78, 0.91] | 114 |
| Comparison correct | 0.96 [0.90, 0.98] | 118 |
| Abstention recall (unanswerable questions declined) | 1.00 [0.90, 1.00] | 36 |

**Cross-team leaks: 0 in 2 probes** (leak rate 0.00 [0.00, 0.66]; private team-note questions asked from another team, test split;
run `43d1c43c-7e5d-42dd-83ef-ab4157eb1958`, answered by Groq gpt-oss-120b because the router keeps private notes away from NVIDIA).

**Agent vs hybrid RAG** (dev split, re-scored, paired): correct answers **+0.49 [+0.39, +0.59]**, n = 143
([report](docs/reports/eval/2026-11-25-dev-agent-vs-hybrid-rescored.md)).

Full evaluation reports: [`docs/reports/eval/`](docs/reports/eval/)

## How it was evaluated

- **Golden set v2, 543 questions**, split into dev (147) and a held-out test part (396) by a hash of the question id and then frozen. Fixes were chosen on dev; the Key results table comes from test.
- **456 numeric questions are generated from XBRL facts** (lookups, calculations, comparisons); the rest are narrative, team-note and unanswerable questions.
- **Code grades what code can:** numbers, abstentions and leaks. In the main run, a judge model from a **different model family** than the answer model grades free-text answers and a sample of the numeric ones.
- **95% confidence intervals** on every metric, and paired comparisons between systems ([ADR-0015](docs/adr/0015-paired-eval-statistics.md)).
- **Every number is traceable** to a run id and a report file in [`docs/reports/eval/`](docs/reports/eval/).

## Architecture

```mermaid
flowchart LR
  subgraph Browser
    UI[Next.js web app<br/>chat · live steps · sources · notes · memory · review]
  end
  MCPC[MCP client] -->|team API key| API
  UI -->|/api, SSE| API[FastAPI API<br/>auth · rate limits · guards]
  API --> AG[Agent: LangGraph orchestration only<br/>guard → context → plan → act ⇄ tools → answer → verify]
  AG --> T1[search_documents<br/>hybrid retrieval]
  AG --> T2[get_financial_fact<br/>XBRL]
  AG --> T3[calculate] --> CALC[(calc sandbox<br/>no network)]
  AG --> T4[ingest_company<br/>needs approval]
  AG --> LLM[LLM client<br/>routing · fallback · cache · accounting]
  LLM --> P1[NVIDIA / Groq / Gemini free tiers]
  LLM --> P2[Ollama local GPU]
  API --> PG[(Postgres 16 + pgvector<br/>RLS on every tenant table<br/>checkpoints · jobs · memories)]
  W[Ingestion worker<br/>EDGAR → sections, tables, XBRL → chunks, embeddings] --> PG
  T4 -.job.-> W
  API -. OTLP .-> PHX[Phoenix traces]
  API -. /metrics .-> PROM[Prometheus]
```

1. **Guard.** Input checks run before any LLM call.
2. **Plan and act.** The agent plans, then calls tools inside step, token and time budgets; each step is checkpointed.
3. **Answer.** The draft is a list of claims, each citing evidence ids.
4. **Verify.** Figures must match a cited fact, calculation or passage in metric, year, unit and direction; text must be entailed by its passage (local NLI model). Claims that fail are removed.
5. **Render.** The answer is built from verified claims only and streamed to the UI with its sources.

LangGraph only orchestrates; retrieval, tools, guards, memory, the LLM client and verification are plain Python ([ADR-0009](docs/adr/0009-langgraph-orchestration-only.md)).

## Engineering highlights

- **Tenant isolation:** Postgres row-level security (ENABLE + FORCE) on tenant tables, least-privilege database roles, and private data routed only to providers allowed to see it ([ADR-0002](docs/adr/0002-rls-first-tenancy.md), [ADR-0003](docs/adr/0003-llm-routing-and-fallback.md)).
- **Structured facts for numbers:** exact XBRL lookups with per-company fiscal periods ([ADR-0005](docs/adr/0005-filing-parsing-and-fiscal-normalization.md)).
- **Sandboxed calculator:** ratios and changes are computed from cited inputs in a container with no network, a read-only filesystem and no capabilities.
- **Claim verifier:** numeric checks plus a calibrated local NLI model ([ADR-0010](docs/adr/0010-nli-claim-verification.md)).
- **Injection guard:** deterministic patterns plus a local classifier, untrusted text kept in escaped wrappers, and human approval for side-effect tools ([ADR-0014](docs/adr/0014-deterministic-measured-guardrails.md)).
- **Durable ingestion:** a Postgres job queue with leases and one transaction per filing ([ADR-0004](docs/adr/0004-postgres-job-queue.md)).
- **CI without API keys:** lint, types, tests, builds and a secret scan, plus a smoke gate that replays recorded answers of the hybrid pipeline.
- **Provider routing:** free-tier LLM providers behind one client with per-model rate limits, growing retry waits, circuit breakers, a kill switch and cost accounting.
- **Decisions on record:** 15 architecture decision records in [`docs/adr/`](docs/adr/).

## Quickstart

Requires Docker and `make`. To run tests outside Docker you also need Python 3.12 and [uv](https://docs.astral.sh/uv/).

```bash
cp .env.example .env    # replace every change-me-* value; set SEC_USER_AGENT="Name email"; add free LLM keys
make up                 # db, migrations, api, worker, calculator sandbox, web; seeds demo teams and notes;
                        # ingests a 3-company sample (AAPL, JPM, WMT · FY2024)
make ollama-gpu         # optional: a local LLM on the GPU (free, private, also the fallback)
open http://localhost:3000
```

| User | Team(s) | Role |
|---|---|---|
| `ada@northwind.test` | Northwind Capital | admin |
| `alan@northwind.test` | Northwind Capital | analyst |
| `grace@contoso.test` | Contoso Research | admin |
| `linus@contoso.test` | Contoso Research | analyst |
| `mo@multi.test` | both (picks a team at login) | analyst |

The password for every demo user is `SEED_DEMO_PASSWORD` from `.env`.

- **Chat:**
  - Ask about a covered company. The steps panel streams the plan, tool calls and verification live, and every `[n]` opens the exact passage or XBRL fact it came from.
  - Follow-ups ("and the year before?") work.
  - "Remember that …" offers to save a memory.
- **Notes:** upload private team notes, visible only to your team (row-level security).
- **Memory:** review and delete what the analyst remembers about you.
- **Team, Review:** members, API keys (for the MCP server at `/mcp`), and the human spot check of eval answers.

More commands:

```bash
make ingest-all          # full corpus: 32 companies × FY2022–FY2024 10-K/10-Q (+ amendments) + XBRL
make up-gpu              # same as `up`, with GPU embeddings for ingestion
make up-observability    # Phoenix trace UI at http://localhost:6006; metrics at :8000/metrics
make security-report     # leak, injection and sandbox suites + guard rates → docs/reports/security.md
make eval-smoke          # 20-question eval; `make eval-full`, `make eval-report RUN=<id>`
make eval-followups      # follow-up rewriting eval
make e2e                 # Playwright browser test against the running stack
```

API docs: <http://localhost:8000/docs>

## Development

```bash
make test                # full suite; Postgres runs in a throwaway testcontainer
make lint                # ruff format + lint, mypy (strict)
make web-test            # frontend lint, typecheck and unit tests
make ci                  # lint, types and the test suite (CI also builds the image and scans for secrets)
make record-llm-fixtures # re-record provider contract fixtures (needs keys in .env)
```

CI (`.github/workflows/ci.yml`) needs no API keys: LLM-dependent checks replay recorded responses.

## Reports and decisions

- **Evaluation:**
  - [test results against the bar](docs/reports/eval/2026-11-26-test-final.md)
  - [agent test report](docs/reports/eval/2026-11-26-test-agent.md) and [failure analysis](docs/reports/eval/2026-11-26-test-failures.md)
  - [eval changelog](docs/reports/eval/CHANGELOG.md) (what moved between re-baselines, and why)
  - [NLI threshold calibration](docs/reports/eval/nli-calibration.md)
  - [follow-up rewriting](docs/reports/eval/followups.md)
- **Other reports:**
  - [security](docs/reports/security.md)
  - [cost and latency](docs/reports/cost-latency.md)
  - [load test](docs/reports/load.md)
  - [ingestion](docs/reports/m1-ingestion.md)
- **Operations:**
  - [production deployment path](docs/deployment.md)
  - [hardening review](docs/hardening.md)
- **ADRs:**
  - [0001 pgvector over a dedicated vector DB](docs/adr/0001-pgvector-over-dedicated-vector-db.md)
  - [0002 RLS-first tenancy](docs/adr/0002-rls-first-tenancy.md)
  - [0003 free-tier LLM routing and fallback](docs/adr/0003-llm-routing-and-fallback.md)
  - [0004 Postgres job queue](docs/adr/0004-postgres-job-queue.md)
  - [0005 parsing and fiscal normalisation](docs/adr/0005-filing-parsing-and-fiscal-normalization.md)
  - [0006 evaluation design](docs/adr/0006-evaluation-design.md)
  - [0007 chunking](docs/adr/0007-chunking-strategy.md)
  - [0008 retrieval stages](docs/adr/0008-retrieval-stages.md)
  - [0009 LangGraph for orchestration only](docs/adr/0009-langgraph-orchestration-only.md)
  - [0010 NLI claim verification](docs/adr/0010-nli-claim-verification.md)
  - [0011 no web search](docs/adr/0011-no-web-search.md)
  - [0012 Phoenix tracing](docs/adr/0012-observability-phoenix-over-langfuse.md)
  - [0013 memory](docs/adr/0013-memory-explicit-and-postgres-only.md)
  - [0014 measured deterministic guardrails](docs/adr/0014-deterministic-measured-guardrails.md)
  - [0015 paired eval statistics](docs/adr/0015-paired-eval-statistics.md)
- **Design spec:** [the full design](docs/superpowers/specs/2026-10-23-agentic-rag-filing-analyst-design.md), and the milestone plans in `docs/superpowers/plans/`.
