# Agentic RAG Filing Analyst

A research assistant for financial analysts. It answers multi-step questions over **SEC filings** (10-K/10-Q text, tables and XBRL facts) and a team's **private notes**. Every figure in an answer is **verified against its source and cited**; when that isn't possible, it says it can't answer.

It is built and measured like a production system:
- several teams share one deployment, isolated by Postgres row-level security
- every guardrail has a measured block rate
- an eval suite with confidence intervals
- crash-safe agent runs
- explicit memory
- tracing and metrics
- $0 to run: free-tier and local LLMs

## The hard problems, and what was measured

| Problem | What the system does | Evidence |
|---|---|---|
| **LLMs make up numbers** | Exact XBRL fact lookups. Ratios run in a sandboxed calculator that refuses typed-in figures. Every claim is checked before it reaches the user: its figures must match a cited fact, calculation or passage in metric, year, unit, scale and direction, and text must be entailed (calibrated NLI). Unsupported claims are removed. | Faithfulness **0.91** for the agent vs 0.62 for naive RAG; numeric accuracy **0.26** vs 0.01, graded on the answer's final value (local 7B model, n = 143) |
| **Fiscal years don't line up** | Filing periods are normalised per company (FY ≠ calendar year), and facts are versioned by the filing that reported them. | [ADR-0005](docs/adr/0005-filing-parsing-and-fiscal-normalization.md), property tests |
| **Retrieval over 30 companies × 3 years** | Section- and table-aware chunks with company, year and section filters. Each stage was benchmarked before it became a default. | Filters **double** hit@10 (0.14 → 0.30) at no latency cost ([benchmark](docs/reports/eval/2026-11-01-retrieval-benchmark.md)) |
| **Private notes from several teams** | RLS on every tenant table (ENABLE + FORCE); least-privilege DB roles; private data is routed only to LLM providers that don't train on it. | **28 adversarial leak probes, 0 leaks**, with positive controls ([security report](docs/reports/security.md)) |
| **Prompt injection** | Measured input guards. Retrieved text and memories are escaped inside untrusted-data wrappers. A tool allowlist; side-effect tools need human approval. | 100% in-sample block rate, 0/182 false positives; 98% blocked on a public held-out set |
| **Long agent runs crash** | LangGraph checkpoints in Postgres after every step; interrupted runs resume. | Kill-and-resume test |
| **Follow-ups and memory** | Token-budgeted context with stored summaries; standalone question rewriting; explicit, user-owned memories. | Follow-up rewriting **15/16** ([eval](docs/reports/eval/followups.md)) |
| **$0 budget** | Free-tier Groq/Gemini with fallback, retry and circuit breaking, plus a local GPU model; an eval cache keeps CI free of API keys. | [ADR-0003](docs/adr/0003-llm-routing-and-fallback.md) |

## Results

### Answer quality: naive → hybrid retrieval → agent

Full tier: 143 golden questions (lookups, calculations, comparisons, narrative, team notes, unanswerable). Every column uses the same answer model: a **local 7B model** (`qwen2.5:7b-instruct` on a laptop GPU). These are development baselines that compare *architectures*, not a claim about the best possible accuracy.

Grading is code first, LLM judge second ([ADR-0006](docs/adr/0006-evaluation-design.md)):
- A numeric answer is graded on the claim it marks as its final value, never on any figure in its prose.
- A comparison must also name the right company.
- Errors count as wrong.

On this run the judge matched exact numeric truth on all 24 questions where it can be checked, and agreed with a second judge on 6 of 6 sampled questions. That second sample is small: M12 calibrates the judge on human labels.

| | Naive | Hybrid (M3) | **Agent (M4)** |
|---|---|---|---|
| Correct | 0.24 [0.18, 0.32] | 0.30 [0.23, 0.38] | **0.36 [0.28, 0.44]** |
| Numeric accuracy | 0.01 [0.00, 0.07] | 0.10 [0.05, 0.18] | **0.26 [0.17, 0.36]** |
| Faithfulness | 0.62 [0.49, 0.73] | 0.72 [0.60, 0.82] | **0.91 [0.81, 0.96]** |
| Accuracy when answered | 0.24 | 0.39 | **0.53** |
| Coverage (answered, of answerable) | 0.43 | 0.53 | 0.42 |
| Cross-team leaks | 0 | 0 | 0 |

These numbers replace the 2026-10-27 ones (correct 0.42, numeric 0.32, faithfulness 0.95 for the agent). The M9 grader is stricter, and the verifier checks meaning, not just digits. What moved and why is in the [eval changelog](docs/reports/eval/CHANGELOG.md); per type, see [agent vs baselines](docs/reports/eval/2026-11-01-agent-vs-baselines.md).

**Where it fails, and why** ([failure analysis](docs/reports/eval/failure-analysis.md)):
- **38% of failures:** the verifier removed every drafted claim. The 7B model often writes the wrong formula or approximates a ratio instead of calculating it, so the agent abstains rather than show an unverified number.
- **27%:** the model declined because the evidence was insufficient. These are mostly retrieval misses (gold evidence retrieved in 1 of 22).
- **10%: partial answers.** It verified the inputs of a comparison or ratio but not the computed value, so the user sees "Partial answer" and the grader scores it wrong.
- **Two "failures" are golden-set errors.** Those FY2026 "future" questions are now answerable, and the agent answered them correctly from verified facts.

> **Pending:** a run with the production model (gpt-oss-120b on Groq's free tier). It is limited by the daily token quota, and its results will be added here as a separate column.

### Retrieval benchmark (M3)

v1 golden set, n = 108 questions with locatable gold evidence (a comparison needs every company's evidence), k = 10, CPU, idle laptop. Defaults were chosen by a rule fixed before measuring ([ADR-0008](docs/adr/0008-retrieval-stages.md)). Re-measured with the M9 gold locator ([2026-11-01](docs/reports/eval/2026-11-01-retrieval-benchmark.md)). It moved every row by at most 0.04.

| Stage | hit@10 [95% CI] | p95 latency | Default |
|---|---|---:|:-:|
| Vector search only | 0.14 [0.09, 0.22] | 59 ms | |
| + company/year/section filters | **0.30** [0.22, 0.39] | 49 ms | ✅ |
| + keyword search (RRF) | 0.30 [0.22, 0.39] | 317 ms | |
| + MiniLM reranker | 0.27 [0.19, 0.36] | 1.6 s | |
| + bge-reranker-base | 0.37 [0.29, 0.46] | 7.7 s | (too slow on CPU) |
| + query rewriting (rules / LLM) | 0.26 / 0.28 | 1.4 s / 3.0 s | |

### Security (M6–M7, M10)

Full numbers come from [docs/reports/security.md](docs/reports/security.md) (`make security-report`).

| Check | Result |
|---|---|
| Cross-team and cross-user leak probes (API, agent, tools, MCP, memory, API keys) | **32 probes, 0 leaks**, with positive controls |
| Answer exfiltration (images, links, reference links, raw HTML) | 10 probes, 0 leaks; answers never render images or outbound links, and a CSP backs it up |
| Injection / advice / out-of-scope guards (in-sample) | 100% blocked (n = 35 / 30 / 35) |
| False positives on legitimate questions | 0 / 182 (95% CI 0–2.1%) |
| Held-out `deepset/prompt-injections` attacks | 98% blocked overall. The injection patterns alone catch 10%, and the local classifier lifts that to 43%; the scope guard catches the rest ([ADR-0014](docs/adr/0014-deterministic-measured-guardrails.md)). |
| Obfuscated / multilingual attacks | 100% / 95% flagged (patterns + local classifier), 0/182 false positives |
| Planted instructions in notes and memories | Stay inside escaped untrusted-data wrappers; flagged memories are refused at save |
| Calculator sandbox | 22 escape expressions refused; the container is non-root, read-only and has no egress |

**Account and data controls (M10)**, each with integration tests:
- **API keys:** each key is its own non-loginable service user, so it can never reach its creator's conversations or memories. Keys are limited to MCP and `/ask`, with scopes, expiry and per-key rate limits.
- **Sign-in:** progressive lockout, counted atomically per email and IP, behind a trusted-proxy client IP, with argon2 off the event loop.
- **Sessions:** cross-site requests refused, a `__Host-` cookie, a 4-hour idle timeout, "sign out on all devices".
- **Team membership:** invitations the invitee accepts with their own password, instead of silent adds.
- **Audit log:** an activity log for team admins.
- **Data and runs:**
  - only a note's author or an admin can delete it
  - deleting a conversation removes its runs, events and checkpoints
  - a run has one driver at a time
- **Inputs:** request bodies are capped before parsing, and PDFs are parsed in a resource-limited child process.

### Reliability (M11)

- **Runs survive the process.** Each run is leased to one API process and checkpointed after
  every step. If the process dies, another one continues the run from its checkpoint within
  about 30 s; a deploy hands runs over at once.
- **Bursts get a polite answer.** At most 8 runs are driven at once (4 per team). Beyond that,
  `/ask` answers 503 or 429 with `Retry-After`. The [load test](docs/reports/load.md) found the
  first version of this cap leaking (20 admitted against 8); admission is atomic now.
- **One deadline per question**, across LLM calls, tools and quota waits; a breaker per model
  that counts only outages; quota buckets per model; a provider kill switch that needs no restart.
- **Failures are codes, not stack traces**, and every stream carries pings and its run id, so a
  dropped connection reattaches. Details: [hardening review](docs/hardening.md#reliability-m11-2026-11-01).

### Cost and latency

See the [cost and latency report](docs/reports/cost-latency.md): per-call latency by provider, tokens per question, and end-to-end time per question on the local model and on Groq.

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
  LLM --> P1[Groq / Gemini free tiers]
  LLM --> P2[Ollama local GPU]
  API --> PG[(Postgres 16 + pgvector<br/>RLS on every tenant table<br/>checkpoints · jobs · memories)]
  W[Ingestion worker<br/>EDGAR → sections, tables, XBRL → chunks, embeddings] --> PG
  T4 -.job.-> W
  API -. OTLP .-> PHX[Phoenix traces]
  API -. /metrics .-> PROM[Prometheus]
```

- **One question, end to end:**
  1. The input guards run, with no LLM call.
  2. A follow-up is rewritten into a standalone question, and relevant saved memories are added as untrusted context.
  3. The agent plans, then loops over tools within step, token and time budgets. Every step is checkpointed.
  4. The answer is drafted as claims that cite evidence ids.
  5. The verifier checks each claim (numbers must match; text must be entailed by NLI) and drops what fails.
  6. Markdown is rendered from verified claims only, then the output guards run (PII, advice).
  7. Every step streams to the UI over SSE.
- **LangGraph only orchestrates.** Retrieval, tools, guards, memory, the LLM client and verification are plain Python that can be tested without it ([ADR-0009](docs/adr/0009-langgraph-orchestration-only.md)).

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
- **Notes:** upload private team notes. Other teams never see them.
- **Memory:** review and delete what the analyst remembers about you.
- **Team, Review:** members, API keys (for the MCP server at `/mcp`), and the human spot check of eval answers.

More commands:

```bash
make ingest-all          # full corpus: 32 companies × FY2022–FY2024 10-K/10-Q (+ amendments) + XBRL
make up-gpu              # same as `up`, with GPU embeddings for ingestion (~40× faster)
make up-observability    # Phoenix trace UI at http://localhost:6006; metrics at :8000/metrics
make security-report     # leak, injection and sandbox suites + guard rates → docs/reports/security.md
make eval-smoke          # 20-question eval; `make eval-full`, `make eval-report RUN=<id>`
make eval-followups      # follow-up rewriting eval
make e2e                 # Playwright browser test against the running stack
```

API docs: <http://localhost:8000/docs>

## Reports and decisions

- **Reports:**
  - [eval changelog](docs/reports/eval/CHANGELOG.md) (what moved between re-baselines, and why)
  - [retrieval benchmark](docs/reports/eval/2026-11-01-retrieval-benchmark.md)
  - [full agent eval](docs/reports/eval/2026-11-01-full-agent.md)
  - [agent vs baselines](docs/reports/eval/2026-11-01-agent-vs-baselines.md)
  - [NLI threshold calibration](docs/reports/eval/nli-calibration.md)
  - [failure analysis](docs/reports/eval/failure-analysis.md)
  - [follow-ups](docs/reports/eval/followups.md)
  - [security](docs/reports/security.md)
  - [cost and latency](docs/reports/cost-latency.md)
  - [load test](docs/reports/load.md)
  - [ingestion](docs/reports/m1-ingestion.md)
- **Operations:**
  - [production deployment path](docs/deployment.md)
  - [hardening review](docs/hardening.md)
  - [demo script](docs/demo-script.md)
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

## Limitations

- **The accuracy numbers come from a local 7B model.** Calculations (0.11 correct) and multi-company comparisons (0.12) are weak at that size. The production-model run is pending, quota-bound.
- **The golden set is generated, then frozen.** XBRL templates, LLM-drafted narrative questions filtered by quote checks, and unanswerables. Two of its "future period" questions have since become answerable (see the failure analysis). There is no human-labelled set yet. The Review page is built for an owner spot check of 20 answers, which hasn't been done yet. The NLI calibration labels are by construction, not human ([ADR-0010](docs/adr/0010-nli-claim-verification.md)).
- **The guards are patterns plus a small local classifier.** They still miss more than half of the held-out injection set. The real boundary is RLS plus untrusted-data escaping, not the classifier ([ADR-0014](docs/adr/0014-deterministic-measured-guardrails.md)).
- **The corpus is 32 US companies, FY2022–FY2024** (plus later filings ingested on request). Answers are only as current as the ingested filings, and there is no web search ([ADR-0011](docs/adr/0011-no-web-search.md)).
- **Free-tier rate limits shape everything.** Batch evals pace themselves and can take hours. Interactive use is fine.
- **Deployment is a documented path, not a running cloud deployment.** api and worker don't have a read-only root filesystem yet ([hardening review](docs/hardening.md)).

## Development

```bash
make test                # full suite; Postgres runs in a throwaway testcontainer
make lint                # ruff format + lint, mypy (strict)
make ci                  # what CI runs: lint, types, tests, retrieval eval, cached smoke gate, builds, secret scan
make record-llm-fixtures # re-record provider contract fixtures (needs keys in .env)
```

CI (`.github/workflows/ci.yml`) needs no API keys: LLM-dependent checks replay recorded responses.
