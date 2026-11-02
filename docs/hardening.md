# Image and runtime hardening review

Reviewed 2026-10-28 against spec §18 ("production-grade images") and §11.3 (sandbox).

| Check | api / worker | web | calc (sandbox) | db |
|---|---|---|---|---|
| Multi-stage build, no build tools in the final image | ✅ uv builder → slim runtime | ✅ deps → build → standalone runtime | ✅ stdlib + one module | upstream image |
| Pinned base images | ✅ `python:3.12.15-slim-bookworm`, `uv:0.11.0` | ✅ `node:24.11-bookworm-slim` | ✅ | ✅ `pgvector/pgvector:0.8.6-pg16` |
| Non-root user | ✅ uid 10001 | ✅ uid 10003 | ✅ uid 10002 | postgres |
| Health check | ✅ `/health/ready` (compose), `/health/live` (image) | ✅ | ✅ | ✅ `pg_isready` |
| Linux capabilities | ✅ all dropped, `no-new-privileges` *(added in this review)* | ✅ same *(added)* | ✅ all dropped | default |
| Read-only root filesystem | ❌ see below | ❌ see below | ✅ + tmpfs `/tmp` | ❌ (data dir) |
| Network | api/worker reach the internet (LLM APIs, SEC) | internal | ✅ internal-only network, no egress | internal |
| Resource limits | graceful-shutdown timeouts | — | ✅ 128 MB, 0.5 CPU, 64 pids | — |
| Host ports | ✅ `127.0.0.1` only | ✅ `127.0.0.1` only | none | ✅ `127.0.0.1` only |
| Least-privilege DB roles | ✅ api = `fa_app` (RLS), worker = `fa_worker`; owner/superuser URLs blanked in their environments | — | no DB | — |
| Secrets | ✅ env only; `.env` git-ignored; gitleaks over the full history in CI | ✅ none in the image | none | env |

**Not done, and why:**
- **Read-only root filesystem for api and worker.** They download the embedding, reranker and NLI models into `/data/models` on first start. Doing it properly means baking the models into the image or pre-populating a volume, then setting `read_only: true` plus tmpfs `/tmp`. Listed in `docs/deployment.md`.
- **Image vulnerability scanning.** It isn't run locally. The recommended CI step is `aquasecurity/trivy-action` on each built image, failing on fixable CRITICAL findings.
- **Resource limits for api and worker.** They are host-dependent; set per environment (see the deployment doc).

Verified after the change: `docker compose up -d --wait api worker web` reports all healthy, and the security suite still passes (`make security-report`).


## Application security (M10, 2026-11-01)

Closed, each with a test:

| Risk | Control | Test |
|---|---|---|
| An API key acting as its creator (could read their conversations and memories) | A service user per key; keys only on MCP, `/ask` and `/auth/me`; scopes; expiry; MCP rate limits | `tests/integration/agent/test_api_key_identity.py`, leak probe `key: creator's rows under RLS` |
| Password guessing | Each attempt is counted atomically before the password check, so parallel bursts are counted too. Progressive lockout per (email, IP), a ceiling per email from anywhere, and a ceiling per IP. The client IP is taken from X-Forwarded-For only when the peer is a trusted proxy (the Next server). argon2 runs in threads, 4 at a time | `tests/integration/test_login_limits.py` |
| Exfiltration through rendered answers | URLs (inline, reference-style, protocol-relative, `www.`), images and HTML stripped server-side, which is the only layer for API and MCP clients; `SafeMarkdown` renders none in the browser; a CSP with `img-src 'self' data:` and `frame-ancestors 'none'` | `tests/security/test_injection.py` (exfiltration probes), `frontend/tests/unit/answer-safety.test.tsx`, `headers.test.ts` |
| Two requests driving one run | A lease per run (M11): one owner at a time, renewed by a heartbeat; a second caller attaches to the run's events instead of driving it | `tests/integration/agent/test_durable_runs.py` |
| Analysts deleting teammates' notes; deleted conversations leaving data | A restrictive DELETE policy; run cascade plus a checkpoint trigger | `tests/integration/agent/test_ownership.py` |
| Obfuscated or multilingual injections | Normalised and decoded scanning; a local classifier | `tests/unit/agent/test_normalize.py`, security report |
| Upload bombs | ASGI body caps before parsing; an upload rate limit; PDF magic bytes; a child process (two at a time) that caps its own memory and output text, under a timeout | `tests/integration/agent/test_upload_limits.py` |
| CSRF, cookie shadowing, forgotten sessions | Fetch Metadata / Origin check; a `__Host-` cookie; idle timeout; logout-all; purge | `tests/integration/test_sessions.py` |
| Silent team adds, no audit trail, forged keys or audit rows | Invitations accepted with the invitee's own password; `audit_events`, whose tenant and actor come from the session context; keys minted only through `auth.create_api_key` (no app INSERT) | `tests/integration/test_audit_invitations.py` |
| Open redirect, bound values in logs, a stalled calc client, eval data visible to any admin | URL-resolved `next`; `hide_parameters`; calc read timeout and length checks; a platform-operator flag | `frontend/tests/unit/login.test.tsx`, `tests/integration/test_db_errors.py`, `tests/unit/agent/test_calc_service.py`, `tests/integration/test_m5_api.py` |

**Residual, known:**
- **Postgres can quote a value it rejects** (a failed cast, a duplicate key) in its own error text, even with `hide_parameters`. Scrubbing database error text in logs is planned for M14.
- **The CSP allows inline scripts** (Next's bootstrap). A nonce-based CSP is a later step. Nothing renders raw HTML, so this is defence in depth.
- **Trusted proxies** default to the private ranges the compose network uses. A deployment with a different topology must set `FA_TRUSTED_PROXIES`.
- **Put a reverse proxy in front of the web container in production.** It must append the client address to `X-Forwarded-For` (Caddy and nginx do).
  - Next passes the header through, and the API takes the right-most untrusted hop.
  - Without such a proxy (local dev), a client can write that header itself. It can then dodge the per-IP limits, but the per-email ceiling (50 attempts in 15 minutes) still caps guessing, and it can't lock anyone else out. That is checked on the running stack: a forwarded `198.51.100.77` is what the audit log records.
- **Deferred minors from the M10 review:**
  - an oversized *chunked* body gets 400, not 413 (it is still cut off)
  - the CSRF check reads only the last Cookie header
  - an invitation to an email with no account can't be used (there is no sign-up)
  - pending approvals outlive a deleted conversation

## Reliability (M11, 2026-11-01)

Each with a test; the load numbers are in the [load report](reports/load.md).

| Failure | What happens now | Test |
|---|---|---|
| The API process dies mid-run | The run's lease (30 s, renewed every 10 s) expires; any process's executor claims it and continues from its last checkpoint. Runs older than 1 hour are not picked up automatically (no silent re-billing after a deploy); their user resumes them | `tests/integration/agent/test_durable_runs.py` |
| A deploy or restart | Shutdown drains: live runs are handed back as `queued` and picked up at once elsewhere. A release never reopens a run that already finished | `test_durable_runs.py` |
| A burst of questions | Admission is checked in the run's insert transaction, one at a time: 8 runs at once overall, 4 per team; beyond that 503 `capacity` / 429 `team_capacity` with `Retry-After` | `test_capacity.py`, `make load` |
| A run that never ends | One deadline (`agent_max_seconds`) covers every LLM call, tool call and quota wait; the agent answers with what it has or abstains `time_budget_exhausted` | `tests/unit/agent/test_deadline.py` |
| Long conversations and tool output | Old tool rounds are stubbed in the prompt (evidence kept), repeated evidence reuses its id, the prompt has a token cap | `tests/unit/agent/test_context.py` |
| One model failing, or a free-tier quota | A breaker per (provider, model) that counts only outages (5xx, timeouts, connection errors); a token bucket per model from `config/llm.yaml`, corrected by `x-ratelimit-*` headers; a run stays on the model it switched to | `tests/unit/llm/test_resilience_m11.py` |
| A provider to turn off now | The kill switch, read every 10 s by every process (below) | `tests/integration/llm/test_kill_switch.py` |
| Stuck queries, forgotten transactions | Role timeouts: `fa_app` statement 15 s, idle-in-transaction 30 s, lock 5 s; `fa_worker` statement 5 min. No transaction is open during an LLM call. Connections are named (`fa-api`, `fa-worker`, `fa-runs`, `fa-probe`) in `pg_stat_activity` | `tests/integration/agent/test_db_hygiene.py` |
| A saturated pool failing the health check | Readiness has its own one-connection engine | `test_db_hygiene.py` |
| Proxies closing quiet streams; dropped streams | `: ping` every 15 s; `X-Run-Id` on the response; the client backfills events with backoff (1, 2, 4, 8 s, then 15 s) | `test_streaming.py`, `frontend/tests/unit/sse.test.ts` |
| Exception text reaching users | A failed run streams a code (`internal_error`, `provider_unavailable`, `time_budget_exhausted`) and a generic message; a crashing tool is a failed step without its details. The exception goes to the log and `agent_runs.error` | `test_errors.py`, `tests/unit/agent/test_registry.py` |
| Comparing evals across prompt changes | A prompt version (a hash over system prompts, output schemas and tool specs) on every run and in the eval config; the smoke gate asks for a re-record when it differs | `tests/unit/agent/test_prompts.py`, `tests/unit/evals/test_gate.py` |

**Operating it:**
- **Turn a provider off** (takes effect within 10 s, no restart), as the database owner:

  ```sql
  INSERT INTO llm_provider_switches (provider, disabled, reason)
  VALUES ('groq', true, 'quota exhausted')
  ON CONFLICT (provider) DO UPDATE SET disabled = excluded.disabled,
      reason = excluded.reason, updated_at = now();
  ```

  Set `disabled = false` to turn it back on.
- **`/health/deps`** reports the database, each route's breaker, switched-off providers, the
  calculator sandbox and the injection classifier as `ok` / `degraded` / `down`. Like
  `/metrics`, it is served on the API port only (the web proxy forwards `/api/*`).
- **Metrics:** `fa_runs_in_flight`, `fa_llm_model_switches`, `fa_stream_seconds`, alongside the
  existing ones.

**Residual, known:**
- **`/health/ready` reports `draining`, but behind uvicorn nobody sees it:** the drain runs in the
  lifespan shutdown, after uvicorn has stopped accepting connections. Take an instance out of
  the load balancer before stopping it (a pre-stop hook); the hand-over itself doesn't depend on
  the probe.
- The caps are per deployment and fixed in config; there is no per-tenant quota or priority.
- The quota figures in `config/llm.yaml` are approximate published free-tier limits. Groq's
  headers correct them on every call; Gemini sends none, so its bucket is only as good as the
  figure.
- An attached second caller can't deliver an approval to a run another process is driving
  (runs waiting for an approval aren't driven, so this needs a narrow race).
