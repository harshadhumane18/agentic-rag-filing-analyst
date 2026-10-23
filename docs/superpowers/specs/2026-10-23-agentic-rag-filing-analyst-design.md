# Agentic RAG Filing Analyst: Design

**Date:** 2026-10-23
**Status:** Draft, awaiting owner approval
**Owner:** Harshad (product decisions). Claude (implementation, under the Superpowers workflow).

Ownership tags used in this document:
- **[Owner]**: a decision the owner made.
- **[Claude's call]**: Claude decided it; the owner can override.
- **[Builder]**: left to whoever implements it.

---

## 1. What this is, and why

A **research assistant for financial analysts** that answers hard, multi-step questions about US public companies from their **SEC filings**. Every number and claim it returns is **traceable to an exact source**: a passage, a table, or an official XBRL fact. When the evidence isn't good enough, it **says it cannot answer** instead of guessing.

**Why it exists.** This is a portfolio project. It must show that the owner can build **production-grade AI systems end to end**: frontend, backend, AI engineering, database, security, evals, operations. It is the first of two projects. The second is an LLM inference gateway, and this app will later route its LLM traffic through it.

**Who looks at it [Owner].** Hiring managers and interviewers, mainly through the **GitHub repo and a demo video**. Few will run it, and fewer will open a live link. The README, the reports and the video are the storefront.

**What the owner wants a reviewer to conclude [Owner].** "This system could be deployed for real": secure, guarded, evaluated, reliable, with memory. The overall production quality is the message. No single feature is.

## 2. Goals, non-goals, anti-goals

### Goals
1. Answer five kinds of question over SEC filings, with verified citations:
   - **lookup**: "What was NVIDIA's FY2024 revenue?"
   - **multi-period calculation**: "Compute Apple's 3-year revenue CAGR."
   - **cross-company comparison**: "Compare JPM and BAC net interest income in FY2023."
   - **narrative and change**: "How did Tesla's risk factors change between the FY2023 and FY2024 10-K?"
   - **unanswerable**: the system must abstain.
2. **Multiple users and teams** [Owner]. Every team sees public filings. Each team uploads **private notes** that only its members can see, enforced in the database.
3. **Production qualities, each one present and proven in v1** [Owner]: security, guardrails, evaluation, reliability and durability, memory, observability, deployability.
4. A **measured, reproducible** quality story: every claim in the README is backed by a number and a command to reproduce it.
5. Run at **$0** [Owner].

### Non-goals (v1)
- Public paid hosting. A free live demo is optional. A documented deployment path is required.
- All of EDGAR. The corpus is deliberately small and deep (§5).
- General web search as an agent tool [Claude's call]. Unverifiable sources would break the trust guarantee.
- Multi-agent setups built for show, a polished or feature-rich UI, fine-tuning, earnings-call audio.
- Large-scale long-term memory (§10 keeps it small).
- Investment advice (§11).

### Anti-goals: failure even if everything technically works [Owner]
**"An interviewer thinks this is just another RAG tutorial with sugarcoating."** This produces concrete rules:
- No feature exists for decoration. If something can't be measured or tested, it isn't in v1.
- The hard problems are visible: README and video lead with them, not with the chat UI.
- Failures are reported honestly in a failure-analysis report.
- Every major choice has a design-decision record (ADR).
- **Every claim made about the project is true.** In particular, the eval may be described as including human review **only because the owner actually does that review** (§13.5).

## 3. Constraints

- **Budget: $0** [Owner]. Only free tiers and local compute.
- **LLMs [Owner]:** Groq free tier first. Every LLM call uses the **OpenAI-compatible Chat Completions API** through our own client, so Project 2's gateway can be swapped in by changing `base_url`.
- **Free-tier quotas are a design constraint.** Groq's free tier is roughly 1,000 requests and ~200K tokens per model per day (third-party figures from Oct 2026, unverified; the app must not hard-code them). One agent question costs roughly 5–10 calls and 10–20K tokens. Caching, cost-tiered evals and provider fallback (§12, §13) exist because of this.
- **Hardware:** laptop with 16 cores, 15 GB RAM and an RTX 4050 (6 GB VRAM). The GPU driver isn't enabled yet. **Nothing may depend on the GPU.** Embeddings, the reranker and NLI models must run acceptably on CPU. The whole stack must fit comfortably in about 10 GB of RAM.
- **Timeline [Owner]:** as fast as possible without lowering quality. Prefer depth over breadth inside each area.
- **Clean room [Owner]:** a new, independent codebase. Nothing is copied from any earlier project.
- **Workflow [Owner]:** Superpowers (design → plan → test-first implementation → review → verification), milestone by milestone, with an owner walkthrough at the end of each milestone (§19).

## 4. Tech stack

| Layer | Choice | Ownership |
|---|---|---|
| Backend | Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2 + Alembic, `uv` for packages | [Owner] FastAPI / [Claude's call] the rest |
| Agent orchestration | **LangGraph**: graph, state, Postgres checkpointer, interrupts | [Owner] |
| Database | **PostgreSQL 16 + pgvector**, Postgres full-text search, **row-level security** | [Owner] after the ADR discussion |
| Frontend | **Next.js** (React, TypeScript) | [Owner] |
| LLM providers | Groq (primary). Fallbacks: Gemini (OpenAI-compatible endpoint, public data only), OpenRouter `:free`, local Ollama | [Owner] Groq / [Claude's call] fallbacks |
| Embeddings, reranker, NLI | Local open-source models on CPU | [Claude's call]; exact models [Builder] |
| Tracing | OpenTelemetry GenAI semantic conventions, exported to **Langfuse** (self-hosted) | [Claude's call] |
| Packaging | Docker + Docker Compose | [Owner] |
| CI | GitHub Actions on a public repo | [Claude's call] |

**The LangGraph rule [Claude's call, accepted by the owner]:** LangGraph handles **orchestration only**: graph topology, state, checkpoints and interrupts. Retrieval, tools, guardrails, memory, the LLM client, answer verification and evals are **our own plain Python**, testable without LangGraph. LangGraph must not call LLM providers directly; every LLM call goes through our client (§12).

**Why pgvector and not a dedicated vector DB [ADR-001, accepted by the owner]:** access control lives in one place (RLS on the same rows as the vectors); one SQL query combines keyword search, vector search, XBRL tables and metadata filters; ingestion is one transaction, with no two-system writes; our scale is a few hundred thousand chunks; it costs $0 and adds no extra service. Retrieval sits behind an interface, so the store could be swapped later.

## 5. Corpus and data

### 5.1 Corpus [Claude's call]
- **About 30 companies across 4 sectors.** Suggested sectors: big tech, banks, retail, energy. The exact list is [Builder]. Pick well-known companies whose filings are clean in XBRL.
- **Form 10-K and 10-Q, fiscal years 2022–2024**, plus any **10-K/A amendments** for those periods.
- **XBRL company facts** for the same companies, from the SEC `companyfacts` API.
- Sources: SEC EDGAR APIs. EDGAR requires a `User-Agent` that contains a contact email, and allows at most 10 requests per second. The fetcher must respect both.
- Raw downloads are cached on disk and **never committed**. The corpus manifest (company list, form types, periods) is committed, so a run is reproducible.

### 5.2 Parsing (the first hard problem)
- Filings are parsed from the **primary HTML/iXBRL document**, not PDFs.
- **Sections** are detected by Item (Item 1, 1A Risk Factors, 7 MD&A, 7A, 8 Financial Statements, …). The section hierarchy is preserved.
- **Tables are extracted as structured tables**: rows, columns, header context, units and scale such as "in millions". Each table is stored in structured form *and* in a text rendering for retrieval.
- Parsing must be robust to formatting differences between filers. It is covered by property-based and golden-file tests.

### 5.3 Structured financial data (the backbone of number accuracy)
- XBRL facts go into relational tables: company, concept (us-gaap tag), value, unit, scale, **period start/end, fiscal year and quarter**, form, filing accession, filed date.
- **Normalization:**
  - fiscal-year vs. calendar-year alignment, since companies end their fiscal years in different months
  - unit and scale normalization
  - mapping common concept synonyms, e.g. `Revenues` vs. `RevenueFromContractWithCustomerExcludingAssessedTax`, through a maintained concept map
- **Amendments and restatements:** facts are **versioned by filing**. The system can answer "as originally reported" or "latest reported", and says which one it used.

### 5.4 Chunking
- Three strategies are implemented and **compared on the eval set**:
  1. fixed-size with overlap
  2. section-aware: split inside Item boundaries
  3. section-aware with tables as separate chunks plus a generated table summary
- The winner is chosen by measured retrieval quality and recorded as an ADR. Losing strategies stay runnable for the benchmark.
- Each chunk's metadata: company, CIK, form, fiscal period, section, filing accession, filed date, char offsets into the source (for citation highlighting), content hash, tenant scope (public, or a team).

### 5.5 Ingestion pipeline
- Runs as **async background jobs**: a Postgres job table with `SKIP LOCKED` workers, with no Redis [Claude's call].
- **Idempotent and incremental:** documents and chunks are keyed by content hash. Re-running changes nothing; a new or amended filing re-indexes only what changed.
- A document, its chunks and its embeddings are written in **one transaction**.
- Job status, progress and errors are visible through the API and UI.

## 6. Users, teams and access control

- **Entities:** `tenants` (teams), `users`, `memberships` with role (`admin`, `analyst`), and per-team `api_keys` for API and MCP access.
- **Roles [Owner]:**
  | Action | Analyst | Admin |
  |---|---|---|
  | Ask questions, use memory, view the team's conversations they own | ✅ | ✅ |
  | Upload, tag and delete their own notes | ✅ | ✅ (any team note) |
  | **Request** a new company (`ingest_company`) | ✅ (goes to the team's approval queue) | ✅ (approved on the spot) |
  | **Approve or reject** pending requests | ❌ | ✅ (own team only) |
  | Manage team members and API keys | ❌ | ✅ |
  | Run the eval review screen | ❌ | ✅ |
- Ingestion changes the **shared public corpus**. Each approval is audited (who requested, who approved, when, arguments). Approved jobs are deduplicated, so two teams requesting the same company trigger one ingestion.
- **Auth:** email + password, with sessions as secure httpOnly cookies (JWT or server-side sessions [Builder]). Passwords are hashed with a modern KDF. API keys are stored hashed.
- **Visibility:** public filings and XBRL facts are visible to everyone. **Private notes, conversations, memories, approvals and saved reports** are visible only to the owning team (and to the owning user, where applicable).
- **Enforcement in the database [non-negotiable]:**
  - The app connects as a **non-superuser role without `BYPASSRLS`**.
  - Each request sets the tenant and user context with `SET LOCAL` inside its transaction.
  - **RLS policies** on every tenant-scoped table, including chunk rows from private notes.
  - Retrieval queries rely on RLS. An application-level filter is defense in depth, not the only guard.
- **Tests:** an adversarial suite (§11.4) proves **0 cross-team leaks**. That includes attempts through the API, through the agent, through the MCP server and through memory.
- **Demo seed:** two teams with several users and sample private notes. One note contains a planted prompt injection for the security demo.
- **RLS is built from M0, not retrofitted** [Claude's call]. Retrofitting row-level security is error-prone.

## 7. Retrieval

- **Hybrid search:**
  - Postgres full-text search, using `tsvector` with a ranking function. This is "keyword search", not literally BM25; the README must say so accurately.
  - pgvector similarity search with an HNSW index.
  - Results fused with **reciprocal rank fusion**.
- **Metadata filters applied before search:** company, form, fiscal period, section and scope. They are extracted from the question.
- **Query rewriting:**
  - Turn a conversational follow-up into a standalone question (§10).
  - Split multi-part questions.
  - Expand financial synonyms, e.g. revenue / net sales / total net revenue.
- **Reranking:** a local cross-encoder over the fused top-N.
- **Retrieval benchmark (required deliverable):** naive vector → hybrid → +rerank → +rewrite. Measures recall@k, MRR and p95 latency on the eval set. Each stage must justify its cost, or the README says it didn't.
- Retrieval sits behind an interface (`Retriever`) so stages can be toggled for the benchmark.

## 8. Agent (LangGraph)

### 8.1 Graph [Claude's call; exact node boundaries are Builder]
```
input_guard → contextualize (memory + rewrite) → plan
   → act ⇄ tools (bounded loop)
   → verify (claims vs evidence)
   → respond | abstain
```
- **Plan:** produce an explicit step list, which the UI shows. Re-planning is allowed once if a step fails or returns nothing.
- **Act:** call tools through a registry. Each tool has a typed input schema, a typed output and a `side_effect` flag.
- **Budgets per run:** max steps, max LLM tokens and max wall-clock time (configurable). When a budget is exceeded, the run degrades gracefully: it answers with what it has, or abstains. It never loops.
- **Streaming:** every node and tool event streams to the client (§15) for the live "agent steps" view.

### 8.2 Tools (v1)
| Tool | What it does | Side effect |
|---|---|---|
| `search_documents` | Hybrid retrieval over public filings and the team's private notes (scope selectable) | no |
| `get_financial_fact` | Exact XBRL fact lookup: company, concept, period, as-reported vs. latest | no |
| `calculate` | Runs a numeric computation in the **sandbox** (§11.3); returns the result and the expression used | no |
| `compare_sections` | Section-level diff of one company's filing section between two periods. Returns added, removed and changed passages | no |
| `ingest_company` | Fetches and ingests a company that isn't yet in the corpus | **yes: needs human approval** |

- **No general web search** [Claude's call].
- **Company not in the corpus [Claude's call]:**
  - The agent checks corpus coverage first. If the company is a valid SEC registrant that isn't ingested, it **does not answer from guesswork**. It replies that the company isn't covered yet and **proposes `ingest_company`**, which goes through approval.
  - On approval, ingestion runs as a **background job**. The run ends with a "ingestion started" message, and the user is notified when it finishes and asks again. The run does not stay paused for minutes.
  - If the name isn't a valid registrant, the agent abstains.
  - **In eval mode, approval interrupts are auto-rejected.** For "company not in corpus" questions, the correct outcome is *abstain or propose ingestion, with no fabricated numbers*; both count as correct.
- **Human approval [Owner]:** any tool with `side_effect=True` triggers a **LangGraph interrupt**.
  - **Admin requester:** an inline approval card is shown, and the run resumes on approve or ends cleanly on reject.
  - **Analyst requester:** the request goes to the team's **approvals list** for an admin, and the run ends with "request sent for admin approval". When an admin approves, the job is queued and the requester is notified when it's done.
  - Approvals are audited: who requested, who approved, when, with what arguments. They are RLS-protected per team.
- **The LLM never does arithmetic in prose.** Numbers in an answer must come from a fact, a table cell or a `calculate` result.

### 8.3 Durability
- The **LangGraph Postgres checkpointer** saves state after every step. A crashed or killed run **resumes from its last checkpoint**. This is a required demo moment.
- **Retries** with exponential backoff and jitter on tools and LLM calls, distinguishing retryable from non-retryable errors.
- **Idempotent tools.** `ingest_company` uses an idempotency key, so a retry can't duplicate work.
- **Deterministic replay:** a past run can be re-executed from recorded LLM responses for debugging.

## 9. Answers, citations, abstention

- **Answer schema (validated):**
  - `answer_markdown`
  - `claims[]`: each with `text`, `kind` (numeric | textual), `citations[]` (chunk id + char span, or XBRL fact id)
  - `confidence`
  - `abstained`, `abstain_reason`
  - `as_of`: as originally reported vs. latest
- **Claim verification before responding:**
  - **Numeric claims:** the value must match the cited fact, table cell or calculation within tolerance, after unit and scale normalization.
  - **Textual claims:** the cited span must support the claim, checked with a **local NLI model** [Claude's call]. This keeps the check free and fast; using an LLM judge here is a fallback option [Builder].
  - **Unsupported claims are removed.** If what remains doesn't answer the question, **abstain** with a reason.
- **Citations in the UI** open the exact passage or table, highlighted in the source viewer.
- **Private notes as evidence [Owner]:**
  - Notes **may be cited**, always labeled **"Team note"** in the answer, citation and source viewer, so they're never confused with SEC filings.
  - **Numbers in an answer must come from SEC data** (XBRL fact, filing table cell, or a `calculate` result over those). A figure found only in a note may be shown, but marked *"per team note, not verified"*. It never counts as a verified numeric claim and is never used as input to `calculate` for a verified result.
  - Textual claims citing notes are verified by the same NLI check as filing text.

## 10. Memory [Owner: small scale, done properly]

**Short-term (within a conversation):**
- Messages are stored per conversation.
- Follow-ups work ("and the year before?", "compare that with Microsoft").
- **Token-budgeted context:** recent turns are kept word for word. Older turns are summarized once the conversation's context exceeds a configured budget. Summaries are stored and reused.
- **Standalone question rewriting** happens before retrieval.

**Long-term (across sessions, small):**
- **Saved by explicit action only:** the user asks the assistant to remember something, or confirms a suggested memory in the UI. Nothing is stored silently.
- Each memory belongs to a user within a team and is protected by **RLS** like everything else.
- Memories are retrieved by relevance (top few) and injected as **clearly marked, untrusted context**. A planted instruction in a memory must not work (it's covered by the injection suite).
- A **Memory page** lets the user view and delete memories. Deletion is a hard delete.
- No external memory framework [Claude's call]; it's built on Postgres tables.

## 11. Guardrails and security

### 11.1 Guardrail layers
| Stage | Guardrails |
|---|---|
| **Input** | Scope check (finance/filings only; polite refusal otherwise); jailbreak and prompt-injection detection; input length limits; per-user and per-team rate limits |
| **Context** | All retrieved text, notes and memories are wrapped as untrusted data with explicit delimiters, never treated as instructions; uploaded notes are scanned at ingestion and suspicious content is flagged (still searchable, and shown flagged); tenant isolation by RLS |
| **Tools** | Tool allowlist; arguments validated against schemas; sandboxed calculation; per-run budgets; human approval for side effects |
| **Output** | Claim verification (§9); schema validation; **no investment advice** (buy, sell or hold recommendations are refused with an explanation); PII redaction |

**Every guardrail is measured.** Each has a test set, and we report its **block rate and its false-positive rate**. A guardrail that blocks good questions is a failure too.

### 11.2 PII
- Uploaded notes pass through **PII detection and redaction** (a local library such as Microsoft Presidio [Builder]) before they're indexed.
- Redaction events are logged without the PII values.

### 11.3 Sandbox for `calculate`
- The code runs in a **separate locked-down container**: no network, read-only filesystem, non-root user, CPU, memory and time limits.
- An **AST allowlist** pre-check runs before execution (arithmetic, a math/statistics subset, no imports or I/O).
- It returns the result or a structured error. Escape attempts are part of the security suite.

### 11.4 Security test suites (required deliverables)
- **Cross-team leak suite:** adversarial probes through the API, the agent, MCP and memory. **Target: 0 leaks.**
- **Prompt-injection suite:** direct injections, injections planted in uploaded notes and in memories, and tool-misuse attempts. Report the block rate.
- **Sandbox escape suite.**
- **Secrets hygiene:** no secrets in the repo (a CI secret scan), `.env` gitignored, `.env.example` documented.
- Results go into a **security report** in the repo.

## 12. LLM client and reliability

- **Our own thin client** using the OpenAI Chat Completions format: chat, streaming, tool calls and structured/JSON output.
- **Provider registry in config**: `base_url`, key env var and model ids per provider. **Model ids are never hard-coded.**
- **Model roles in config:**
  - `reasoning` (planner and answer): e.g. a large Groq model
  - `fast` (rewrite, classify): a smaller model, or local Ollama
  - `judge` and `judge_secondary`: two different model families
- **Fallback chain:** on 429, 5xx, timeouts or a circuit-breaker trip, move to the next provider.
- **Data classification for routing [Claude's call]:**
  - **Public:** requests built only from SEC content plus system prompts. Eval runs and golden-set generation fall here.
  - **Private:** any request containing user-originated data: user questions, conversation history, memories, private notes.
  - **Private requests may only go to providers whose terms say API data isn't used for training.** At design time that means Groq (its terms must be checked at build time and cited in the ADR) and local Ollama. They must **never** go to Gemini's free tier or OpenRouter `:free` models, which may train on or log prompts.
  - **Public requests may use any configured provider.**
  - If no allowed provider is available, a private request **fails gracefully** with a clear "providers busy, try again" message. It never silently routes to a disallowed provider.
  - The rule is enforced in the client by a **routing policy, with tests**, and stated accurately in the security report.
- **Timeouts, retries with jittered backoff, and a circuit breaker** for each provider.
- **Response cache:** keyed by provider, model, messages, tools and parameters; stored in Postgres. Used by evals and replay; for interactive use it can be toggled.
- **Accounting:** tokens, latency and **cost priced as if paid** (from a price table in config), recorded per call and per request.
- **Provider contract tests** for tool-call and JSON-output behaviour on each provider, run against recorded fixtures in CI and live on demand.
- **Project 2 hook:** pointing the client at the future gateway must be a config-only change.

## 13. Evaluation

### 13.1 Golden set
- **About 120 questions**, about 24 for each of the five types (§2).
- **Numeric questions are generated by code from XBRL facts**, using templates for lookup, growth, CAGR, margins and comparisons. Their expected answers are exact and machine-verifiable.
- **Narrative and change questions** are drafted once by an LLM from specific sections, automatically filtered for answerability and leakage, then frozen and versioned. Each records its source section(s) as gold evidence.
- **Unanswerable questions:** future periods, companies that aren't in the corpus, metrics that don't exist, questions that require advice.
- **Team-note questions [Owner]: about 10 extra questions, so about 130 in total.**
  - They are answered from the seeded demo notes and asked as a member of the owning team. Scoring checks that notes are cited and labeled correctly, and that note-only figures are marked unverified.
  - The **same questions asked as another team** must not reveal note content. These double as leak tests.
- **Gold evidence** (for retrieval metrics): the relevant chunk(s), table and/or fact ids for each question.
- The set is versioned in the repo. Changing it bumps its version, and results are always reported against a version.

### 13.2 Metrics
- **Retrieval:** recall@k, MRR.
- **Answers:**
  - numeric accuracy (tolerance- and unit-aware)
  - citation precision (cited evidence supports the claim)
  - faithfulness (share of claims supported)
  - abstention precision and recall
- **Agent trajectory:** expected tools used, no loops, budgets respected, step count.
- **Operations:** p50/p95 latency, tokens, cost priced as if paid.
- **Results are reported with confidence intervals** (bootstrap or Wilson), because n≈120.

### 13.3 Judges
- The **primary LLM judge** grades textual answers.
- **Judge calibration:** on questions with exact verified answers, compare the judge's verdicts with the ground truth and report the **agreement rate**.
- A **secondary judge** from a different model family grades a sample. Disagreements are flagged and reported.

### 13.4 Cost-tiered running (forced by the free tiers)
| Tier | Content | LLM cost | Trigger |
|---|---|---|---|
| Retrieval eval | All 120, retrieval metrics only | Zero (local models) | Every change / CI |
| Smoke eval | 20 fixed questions, end to end | ~0: replayed from the response cache unless prompts, models or config change | Every PR (CI gate) |
| Full eval | All 120, end to end | Spread across providers and days if needed; cached | On demand / before a milestone closes |

- Every run records the **config hash**: model ids, prompts, retrieval settings, golden-set version.
- **CI fails on regression** beyond a configured tolerance against the stored baseline.

**Quota reality and reproducibility rules [Claude's call]:**
- **Scale:** at about 10–20K tokens per question, one full end-to-end run is about 1.2–2.4M tokens. At free-tier daily limits that can take several days per model.
- **No mixing models within a run.** Each model role is **pinned to one model for the whole run**. Using a different model means a different config hash, so it's a *separate* run, never merged into the first.
- **Full runs are resumable.** They checkpoint per question, can stop when the quota is exhausted, and resume the next day. Cached responses make a resumed or repeated run free.
- **Eval data is public SEC content**, so any provider may be used (§12). A run may use Gemini or another provider as long as it is pinned for the whole run.
- **Planned full runs: three.** Baseline (M2), post-agent (M4), final (M8). Day-to-day iteration relies on the free retrieval eval and the cached smoke eval. The chunking comparison uses the retrieval eval only.
- **Per-question token budget:** the agent's budgets (§8.1) are tuned to keep a typical question to about 8–10K tokens, to make full runs practical.
- **Recorded responses for CI:** responses for the 20 smoke questions are **committed to the repo as fixtures**. They contain only public SEC-derived content plus our prompts.
  - When a PR changes prompts, models or config, the smoke cache misses. CI then marks the gate **"stale fixtures: re-record required"** and fails.
  - The developer re-records locally with their keys (one command) and commits the new fixtures. CI never needs API keys.

### 13.5 Human spot check [Owner]
- Near the end of the project, the **owner personally reviews 20 answers** in a **review screen**: question, answer and source passage side by side, with ✅ / ❌ buttons. It takes about 20–30 minutes.
- Labels are stored. **Judge–human agreement** is computed and reported.
- The README describes it accurately, as *"a human spot check of 20 answers"*. It is never presented as a larger human evaluation.

### 13.6 Outputs
- An eval report (markdown, generated) with per-type results, intervals, the retrieval benchmark table and cost/latency.
- A **failure-analysis report**: categorized failures with examples, and what would fix them.
- Every failed question links to its trace (§14).

### 13.7 Targets
Provisional; they are committed only after measuring the baseline:
- numeric accuracy ≥ 90%
- citation precision ≥ 95%
- 0 cross-team leaks
- abstention precision and recall reported
- p95 latency and cost per question reported

## 14. Observability

- **OpenTelemetry tracing** using the GenAI semantic conventions. One trace per request: API → guardrails → rewrite → retrieval stages → agent steps → LLM calls → tools → verification.
- Exported to **self-hosted Langfuse** through a Docker Compose profile. Langfuse self-hosting needs several services (its own Postgres, ClickHouse, Redis, object storage); it runs as an **optional profile** so the core app stays light. Because instrumentation is plain OpenTelemetry, the backend can be swapped (e.g. for Arize Phoenix) if resources are tight [Builder].
- **Structured JSON logs** with a request id and trace id.
- A **Prometheus-format `/metrics` endpoint**: request rate, errors, latency, LLM tokens, cost, cache hit rate, provider fallbacks, guardrail blocks.
- An eval failure links to its trace.

## 15. Backend API

- **FastAPI**, versioned under `/api/v1`, with OpenAPI docs.
- **Endpoint groups:**
  - auth and session
  - teams and members
  - conversations and messages
  - **ask**: streams agent events and the final answer over **Server-Sent Events**
  - sources: fetch a passage or table for the citation viewer
  - notes: upload and list, with scan and PII status
  - memories: list, create, delete
  - approvals: list, approve, reject
  - ingestion jobs
  - eval review (the human spot-check screen)
  - health: liveness and readiness
- Per-user and per-team **rate limiting**.
- **Consistent error model.** Validation everywhere through Pydantic.
- **MCP server** (part of the backend deployment): exposes `search_documents`, `get_financial_fact` and `ask_analyst`. Authenticated by team API key; **tenant-scoped through the same RLS path**.

## 16. Frontend [Owner]

Next.js app, **deliberately minimal and clean**. It exists to show the AI working, not to show off frontend skill [Claude's guess, not contradicted].

**Screens:**
1. **Login.**
2. **Chat:**
   - question box and conversation history
   - a **live agent-steps panel** (plan, each tool call, verification) streaming as it happens
   - answers with **clickable citations** that open a **source viewer side panel** showing the exact passage or table, highlighted
   - **approval cards** inline when the agent asks for approval
3. **Notes:** upload private notes (text, markdown or PDF [Builder]). Each note is **tagged with a company (required) and optionally a fiscal year**; the tags are auto-suggested from the content and confirmed by the user, so search filters include notes correctly. Notes are listed with ingestion, PII and injection-flag status. Admins also see the team's **approvals list** here or in a header badge [Builder].
4. **Memory:** view and delete saved memories.
5. **Review:** the human spot-check screen (§13.5).

UI styling library: [Builder]. An accessible, responsive baseline is required.

## 17. Data model overview

[Builder] owns the exact schema. Required tables or concepts:

- **Tenancy:** tenants, users, memberships, api_keys.
- **Filings:**
  - companies
  - filings: accession, form, period, filed date, amendment-of
  - documents
  - sections
  - chunks: text, embedding, tsvector, offsets, metadata, scope
  - tables: structured content
- **XBRL:** xbrl_facts (versioned by filing), concept_map.
- **Notes:** notes, plus their chunks, which are tenant-scoped.
- **Conversations:** conversations, messages, conversation_summaries, memories.
- **Agent:** LangGraph checkpoint tables, approvals (audited), agent_runs (budgets, outcome, cost).
- **Jobs:** ingestion jobs.
- **LLM:** llm_calls (accounting) and llm_cache.
- **Evals:** eval_runs, eval_results, human_labels.

Every tenant-scoped table has RLS enabled, plus a test proving it.

## 18. Deployment and operations

- **Docker Compose** services: `db`, `api`, `worker`, `web`, `sandbox`, plus an `observability` profile (Langfuse stack) and an optional `ollama` profile.
- **Production-grade images:** multi-stage builds, non-root users, pinned base images, health checks.
- **Migrations** run as a separate one-shot `migrate` service before the API starts.
- **Config** via environment variables with typed settings. Secrets only through env and `.env` (gitignored). `.env.example` is complete.
- **Graceful shutdown:** in-flight requests drain, and workers finish or release jobs.
- **One-command start:** e.g. `make up` brings up the stack and runs a seed command (demo teams, users, notes and a small corpus subset).
- A **documented production deployment path** (doc only): how this would run on a VM or Kubernetes, with managed Postgres, secrets management, scaling of API and workers, backups.

## 19. Testing, CI and workflow

- **Backend tests:**
  - unit tests
  - integration tests against real Postgres (containerized)
  - **property-based tests** for parsing and normalization
  - RLS tests
  - guardrail and security suites
  - provider contract tests on fixtures
  - agent tests with recorded LLM responses
- **Frontend:** a Playwright smoke test of the main flow.
- **Static checks:** ruff, a type checker, and ESLint/TypeScript for the frontend.
- **CI on GitHub Actions:**
  - lint and type checks
  - tests
  - retrieval eval
  - cached smoke eval with a regression gate
  - Docker builds
  - secret scan
- **CI needs no API keys:** LLM-dependent checks replay from cached or recorded responses.
- **Workflow [Owner]:**
  - Each milestone gets a **plan** (owner approves) and is built test-first on its own branch with review.
  - Before closing a milestone: tests and evals pass with evidence, plus a **walkthrough for the owner** of what was built and why, so the owner can defend every part in interviews.

## 20. Showcase deliverables

- **README:**
  - opens with the hard problems and the measured results
  - architecture diagram
  - quickstart
  - links to the reports
  - an honest scope and limitations section
- **ADRs.** At least:
  - pgvector over a dedicated vector DB
  - LangGraph for orchestration only
  - no web search
  - the chosen chunking strategy
  - NLI for claim verification
  - Postgres job queue over Redis
  - the free-tier LLM strategy and fallback rules
  - RLS-first tenancy
- **Reports:**
  - retrieval benchmark
  - eval report with intervals
  - failure analysis
  - security report
  - cost and latency report
- **Demo video script.** Each segment proves one claim:
  1. a multi-step question with clickable citations
  2. an unanswerable question → the assistant abstains
  3. an injection planted in a private note → blocked
  4. another team cannot see the notes
  5. killing the agent mid-run → it resumes
  6. an approval for ingesting a new company
  7. a memory follow-up
  8. a trace in Langfuse
  9. the eval report

## 21. Milestones (build order)

Order [Claude's call]. Each milestone ends with tests, evals where relevant, and an owner walkthrough.

| # | Milestone | Done when |
|---|---|---|
| M0 | **Foundations:** repo layout, Compose, Postgres with **tenancy schema + RLS**, auth skeleton, settings, LLM client (fallback, cache, accounting, contract tests), CI skeleton, tracing wired | Stack starts with one command; RLS tests pass; the LLM client falls back when a provider is forced to fail |
| M1 | **Ingestion + XBRL:** EDGAR fetcher, HTML/iXBRL parsing (sections, tables), XBRL facts with normalization and versioning, chunking (3 strategies), embeddings, async jobs, idempotency | Corpus ingested; re-running is a no-op; parsing and normalization property tests pass |
| M2 | **Eval set + harness:** golden set generation (XBRL templates, narrative drafting, unanswerables), metrics, judges and calibration, cost tiers, reports, **naive baseline** | Baseline numbers published with intervals; CI smoke gate works from cache |
| M3 | **Retrieval:** hybrid + RRF, filters, rewriting, reranking, chunking comparison | Retrieval benchmark table; chunking ADR |
| M4 | **Agent + answers:** LangGraph graph, tools, sandbox, budgets, checkpoint/resume, approvals, answer schema, claim verification, abstention, SSE streaming API, MCP server | Full eval improves on the baseline; kill-and-resume works; approval flow works |
| M5 | **Frontend:** login, chat with live steps, citations and source viewer, approvals, notes, memory and review screens | Playwright smoke passes; main flow demoable |
| M6 | **Security + guardrails hardening:** all guardrail layers, PII, injection scanning, leak, injection and sandbox suites, rate limits | Security report: 0 leaks, block and false-positive rates published |
| M7 | **Memory:** short-term summarization and rewriting, long-term explicit memories with RLS, memory-injection tests | Follow-up evals pass; memory suite passes |
| M8 | **Production polish + showcase:** observability dashboards, `/metrics`, image hardening, deployment doc, **owner's 20-answer human review**, final eval, failure analysis, README, ADRs, demo video | All §20 deliverables present; every README claim is reproducible |

Tenancy and RLS start in M0. Streaming starts in M4. The UI arrives in M5, so M6 and M7 can be shown visually.

## 22. Decisions log

**Made by the owner:**
- Portfolio audience: GitHub repo + demo video; hosting optional.
- Multi-user, multi-team, with private notes.
- Frontend scope: chat, citations with source viewer, live agent steps, notes upload.
- Stack: FastAPI, Next.js, Postgres + pgvector, Docker; Groq via the OpenAI-compatible API.
- LangGraph for the agent loop.
- Production qualities present in v1: security, guardrails, eval, reliability, memory, deployability.
- Memory at small scale, done properly.
- Eval: automated plus the owner's 20-answer human spot check near the end; about 120 questions (quota-driven), plus about 10 team-note questions.
- Private notes can be cited (labeled "Team note"); verified numbers come only from SEC data; notes are tagged with a company at upload.
- Roles: analysts request new companies; only team admins approve (an admin's own request is approved inline).
- Superpowers workflow; $0 budget; clean room; project name `agentic-rag-filing-analyst`.

**Claude's calls (owner may override):**
- Corpus size and shape (~30 companies, 4 sectors, FY2022–2024 10-K/10-Q + amendments).
- No web search tool.
- Postgres job queue instead of Redis.
- Local NLI model for textual claim verification.
- Langfuse as an optional Compose profile, behind OpenTelemetry.
- Private-note content never falls back to the Gemini free tier.
- Fallback providers.
- Approval-gated `ingest_company` as the side-effect tool; for a company that isn't in the corpus, the agent proposes ingestion instead of answering; eval auto-rejects approvals.
- Data classification for LLM routing: user-originated data goes only to non-training providers (Groq, Ollama); public SEC-only requests go anywhere.
- Eval run rules: one pinned model per role per run; resumable multi-day runs; three planned full runs; committed smoke fixtures with re-record on change.
- Milestone order.
- RLS from M0.

## 23. Left to the builder

- Exact companies and sectors.
- Embedding, reranker and NLI model choices, within the CPU and RAM constraints.
- HTML/iXBRL parsing libraries.
- The exact database schema and indexes.
- JWT vs. server-side sessions.
- UI component library.
- The PII library.
- Sandbox mechanism details.
- LangGraph node boundaries.
- Prompt wording.
- Budget values.
- Regression tolerances.
- Note upload formats.
