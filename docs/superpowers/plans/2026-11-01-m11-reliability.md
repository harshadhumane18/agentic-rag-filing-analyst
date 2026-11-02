# M11: Runtime reliability — implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** answers survive process death and multiple API replicas, capacity is refused politely instead of timing out, a run never outlives its deadline, prompts carry only what the model needs, the LLM client degrades per model, the database protects itself, streams stay alive, errors never leak internals, and every run records which prompts produced it.

**Architecture:**
- **Runs become claimable work with a lease**, the pattern the job queue already uses (`jobs.claim`). Every API process runs a small run executor: it drives the runs it creates, heartbeats their lease, and picks up runs whose lease expired (`SKIP LOCKED`).
- **A request streams its run's events:** from the in-process queue when this process drives the run, otherwise by tailing `agent_events`. Resuming a run that is already being driven attaches to its stream instead of driving it twice.

**Tech stack:** FastAPI, asyncio, psycopg3 pool, Postgres 16 (definer functions, `SKIP LOCKED`, role settings), LangGraph, httpx, Next.js.

**Spec:** [2026-10-28-production-hardening-roadmap.md](2026-10-28-production-hardening-roadmap.md) §M11.

## Global Constraints

- $0 and local. Migrations are reversible and covered by `tests/integration/test_migrations.py` (raise `FIRST_CHECKED` only if needed).
- Run-table writes that cross users (claiming someone's run) go through `SECURITY DEFINER` functions. The app role never gets broader table access.
- Long jobs run under `systemd-run --user` with unique unit names. Tests run from `backend/` with `set -o pipefail`.
- Commits end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Work on branch `m11-reliability` from `main`, and merge after review (the owner asked for finished milestones in `main`).

## Review Focus

1. **A process killed mid-run:** another process finishes the run, its events continue under the same run id, and no step's side effect (ingestion approval) runs twice.
2. **Two requests resuming the same run:** one drives, the other attaches. They never interleave two drivers' events.
3. **A slow or hung provider:** the run ends by its deadline with a clear outcome, and the API keeps answering health checks and other users.
4. **A client that disconnects and comes back:** it sees the full event history and the final answer.
5. **An error inside a run:** the client sees an error code and the run id, never a Python exception message.

---

### Task 1: Durable run execution (leases, executor, sweeper, graceful shutdown)

**Files:**
- Create: migration `0021_run_leases.py`, `backend/src/filing_analyst/agent/executor.py`
- Modify: `agent/runner.py`, `agent/router.py`, `api/app.py`
- Test: `tests/integration/agent/test_durable_runs.py`

**Interfaces:**
- **Migration:** `agent_runs` gains `owner_id text`, `lease_until timestamptz` and `heartbeat_at timestamptz`, plus status `queued`.
- **Definer functions**, each checking the run row, not the caller's tenant:
  - `agent.claim_run(run, owner, lease_s) -> bool` claims a specific run that is queued, interrupted, or running with an expired lease (or already owned by `owner`).
  - `agent.claim_next_run(owner, lease_s) -> (id, tenant_id, user_id, role, eval_mode)` takes the oldest such run, `FOR UPDATE SKIP LOCKED`.
  - `agent.heartbeat_run(run, owner, lease_s) -> bool` returns false when the lease was lost.
  - `agent.release_run(run, owner, status)` releases the run with the given status.
- **`AgentRunner`:**
  - `owner_id` (host-pid-random).
  - `start` inserts the run as `queued`, claims it, and drives it.
  - `resume` claims if free; otherwise it attaches with `tail(p, run_id, after_seq)`, which polls `agent_events` every 0.25 s until `run_finished`.
  - While driving, a heartbeat task extends the lease every `lease_s / 3`. Losing the lease cancels the drive.
  - `drain()` on shutdown cancels local drives and releases them as `queued`, so another process continues.
- **`RunExecutor`** (one per API process, started in lifespan): every `poll_s`, `claim_next_run` and drive it with no attached client (events still go to `agent_events`).
- **`agent.sweep_interrupted` is retired:** expired leases are the orphan signal.
- **The M10 reservation and advisory lock are replaced** by the lease. The in-process `_live` check stays, for same-process double resumes.

- [ ] **Step 1: Write the failing tests.**
  - `test_another_runner_finishes_a_run_whose_owner_died`: runner A starts a run on a scripted LLM that blocks; A's drive task is cancelled without releasing (a crash); the lease expires (short `lease_s`); runner B's executor claims it, and the run finishes `done` with events continuing in sequence.
  - `test_resume_of_a_live_run_attaches`: two resumes give one driver; both streams end with the same `run_finished`.
  - `test_graceful_drain_requeues`: after drain, the run is `queued`, owner null.
  - `test_lost_lease_stops_the_driver`.
- [ ] **Step 2: Run them and confirm they fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run them, plus `tests/integration/agent`, and confirm they pass.**
- [ ] **Step 5: Commit.**

### Task 2: Capacity control

**Files:** migration `0022_run_capacity.py` (`agent.active_runs()` definer returning global and per-tenant counts of live leases), `agent/router.py`, `api/app.py` (pool size), `metrics.py`, `config.py`. Test: `tests/integration/agent/test_capacity.py`.

**Interfaces:**
- **Caps:** `max_concurrent_runs` (default 8) and `max_concurrent_runs_per_team` (default 4), checked in `/ask` before the insert. Over a cap: 503 `capacity` (global) or 429 `team_capacity`, with `Retry-After: 5`.
- **The checkpoint pool** is `AsyncConnectionPool(min_size=2, max_size=max_concurrent_runs + 2, timeout=10)`.
- **Gauge:** `fa_runs_in_flight{owner}`.

- [ ] Tests: the caps are hit and refused with Retry-After; a run finishing frees capacity.
- [ ] Implement, run the tests, commit.

### Task 3: One deadline end to end

**Files:** `agent/nodes.py`, `agent/tools/registry.py`, `agent/state.py`. Test: `tests/unit/agent/test_deadline.py`.

**Interfaces:**
- **`remaining(state, budgets) -> float`.** `_chat` wraps each LLM call in `asyncio.timeout(remaining)`, and `registry.call` wraps each tool. When there's no time left, nothing more is called.
- **On timeout:**
  - In `act` or `tools`: route to `answer` with the evidence gathered so far.
  - In `answer`: abstain with `time_budget_exhausted`.
  - In `plan`: abstain the same way.
- A run never exceeds `max_seconds` plus a grace of 2 s for verify/respond.

- [ ] Tests: a stubbed LLM that sleeps past the deadline gives a run that ends under `max_seconds + 2` with `time_budget_exhausted` or a verified partial answer; a slow tool is cut off the same way.
- [ ] Implement, run the tests, commit.

### Task 4: Agent context management

**Files:** `agent/nodes.py`, `agent/tools/registry.py`, `agent/state.py`. Test: `tests/unit/agent/test_context.py`.

**Interfaces:**
- **Stubbed transcript:** before each `act` call, tool results older than the latest round become stubs (`"[search_documents: 6 passages -> E4..E9; full text is in the evidence]"`). Evidence keeps the full text.
- **Deduplicated evidence:** a tool result whose ref is already in evidence reuses that evidence id instead of adding a copy.
- **Per-prompt budget:** `max_prompt_tokens` (default 6,000, estimated as chars/4) is checked on the request about to be sent. If it's over, older rounds are stubbed further.
- **Parallel tools:** read-only tool calls in one round run concurrently (`asyncio.gather`) and are reported in call order.
- **Replan:** a round in which every call errored replans once, like an empty round.
- **Memories:** saved memories (already escaped) are included in the answer prompt.

- [ ] Tests: stubs replace old rounds but keep ids; a duplicate ref reuses its id; two tools run concurrently (wall time below the sum); all-errors replans; memories reach the answer request.
- [ ] Implement, run the tests, commit.

### Task 5: LLM client resilience

**Files:** `llm/client.py`, `llm/resilience.py`, `llm/provider.py`, migration `0023_llm_kill_switch.py`. Tests: `tests/unit/llm/test_resilience.py`, `tests/unit/llm/test_client.py`.

**Interfaces:**
- **Breakers** are keyed by `(provider, model)` and count only `SERVER`, `TIMEOUT` and `CONNECTION`. `asyncio.CancelledError` is neutral (it neither opens nor resets a breaker).
- **Rate limiting:** `TokenBucket` per `(provider, model)`, capacity from config (`requests_per_min`, `tokens_per_min`), refilled continuously and corrected from response headers (`x-ratelimit-remaining-requests/-tokens`, `x-ratelimit-reset-*`). `acquire(estimated_tokens)` waits up to the remaining deadline, else fails over as `RATE_LIMITED`.
- **Model stickiness:** a run stays on the model of its first successful call. A later fallback switch is recorded as an `llm_switch` agent event.
- **Kill switch:** `llm_provider_switches(provider, disabled, reason, updated_at)`, read with a 10 s cache. A disabled provider is skipped without a restart (an admin SQL statement, documented).

- [ ] Tests: a model's breaker doesn't block a sibling model; cancellation doesn't trip it; the bucket delays the call; headers shrink the bucket; a disabled provider is skipped; a switch is recorded.
- [ ] Implement, run the tests, commit.

### Task 6: Database hygiene

**Files:** `memory/context.py`, `agent/runner.py`, `db/engine.py`, migration `0024_role_timeouts.py`, `api/health.py`. Test: `tests/integration/test_db_hygiene.py`.

**Interfaces:**
- **Summarising:** the conversation summary's LLM call runs outside any DB transaction. It reads, then calls the LLM, then upserts conditionally (`where covered < :n`).
- **Role settings (`ALTER ROLE`):**
  - `fa_app`: `statement_timeout 15s`, `idle_in_transaction_session_timeout 30s`, `lock_timeout 5s`
  - `fa_worker`: `statement_timeout 5min`, the same idle and lock timeouts
- **Connection names:** `application_name` (`fa-api`, `fa-worker`, `fa-runs`).
- **Readiness** uses its own small engine (pool size 1), so a saturated app pool can't fail the probe.

- [ ] Tests: no transaction is open during the summary LLM call (a fake LLM asserts `pg_stat_activity` shows no idle-in-transaction for the app name); the role settings are present; readiness answers while the app pool is exhausted.
- [ ] Implement, run the tests, commit.

### Task 7: Streaming

**Files:** `agent/router.py`, `agent/nodes.py` (claim events), `metrics.py`, `frontend/src/lib/sse.ts`, the chat page. Tests: `tests/integration/agent/test_streaming.py`, `frontend/tests/unit/sse.test.ts`.

**Interfaces:**
- **The SSE stream:**
  - sends `: ping` every 15 s
  - carries an `X-Run-Id` header
  - emits a `claim` event per verified claim as soon as verification passes, before `answer`
- **Histogram:** `fa_stream_seconds`.
- **Frontend:** when the stream drops before `run_finished`, the client polls `GET /api/v1/runs/{id}` with backoff (1, 2, 4, 8 s, then every 15 s), then replays the events.

- [ ] Tests: ping frames appear under a slow run; the header is set; claim events come before the answer; the frontend reconnect logic polls with backoff and renders the final answer.
- [ ] Implement, run the tests, commit.

### Task 8: Errors and readiness

**Files:** `agent/runner.py`, `api/health.py`, `api/errors.py`. Test: `tests/integration/test_health.py`.

**Interfaces:**
- **Run errors:** the `error` event carries `code` (`internal_error`, `provider_unavailable`, `time_budget_exhausted`) and a generic message. The exception text goes only to logs and to `agent_runs.error`.
- **`/health/ready`:** DB ping, plus the runner started, plus not draining. During shutdown it returns 503 `draining`.
- **`/health/deps`:** the DB, the calc sandbox, each LLM provider's breaker state and kill switch, and the classifier being loaded, as `ok` / `degraded` / `down`.

- [ ] Tests: a failing tool's exception text never reaches the client; readiness flips while draining; deps reports an open breaker as degraded.
- [ ] Implement, run the tests, commit.

### Task 9: Prompt versioning

**Files:** `agent/prompts.py` (new: `prompt_version()`, a hash over every system prompt and the tool specs), migration `0025_run_prompt_version.py` (`agent_runs.prompt_version`), `evals/agent_pipeline.py` (in the eval config), `evals/report.py`, `evals/gate.py`. Test: `tests/unit/agent/test_prompts.py`.

**Interfaces:**
- `prompt_version() -> str` (12 hex characters) is stored on each run and in the agent pipeline's `config()`, so it lands in the eval config hash.
- The report prints it.
- The smoke gate fails with a clear message when the recorded baseline's version differs: "prompts changed, re-record".

- [ ] Tests: the hash changes when a prompt or tool spec changes; the run row has it; the report shows it.
- [ ] Implement, run the tests, commit.

### Task 10: Measure, review, docs

- [ ] A load test (`scripts/loadtest.py`, httpx, 30 concurrent `/ask` against a scripted LLM). It shows 429/503 with Retry-After at the caps, no 5xx timeouts, and readiness healthy throughout; the results go to `docs/reports/load.md`.
- [ ] Tokens per question before and after Task 4, on the full agent eval (local model, same pins), at equal-or-better correctness. This is recorded in the eval changelog.
- [ ] Update `docs/hardening.md`, `docs/architecture` notes and the README (reliability section). Then a fresh whole-branch review, the fix pass, and the merge into `main`.
