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
| Two requests driving one run | An in-process reservation and an advisory-lock probe give 409; the lock is held on the run's connection | `tests/integration/agent/test_ownership.py` |
| Analysts deleting teammates' notes; deleted conversations leaving data | A restrictive DELETE policy; run cascade plus a checkpoint trigger | `tests/integration/agent/test_ownership.py` |
| Obfuscated or multilingual injections | Normalised and decoded scanning; a local classifier | `tests/unit/agent/test_normalize.py`, security report |
| Upload bombs | ASGI body caps before parsing; an upload rate limit; PDF magic bytes; a child process (two at a time) that caps its own memory and output text, under a timeout | `tests/integration/agent/test_upload_limits.py` |
| CSRF, cookie shadowing, forgotten sessions | Fetch Metadata / Origin check; a `__Host-` cookie; idle timeout; logout-all; purge | `tests/integration/test_sessions.py` |
| Silent team adds, no audit trail, forged keys or audit rows | Invitations accepted with the invitee's own password; `audit_events`, whose tenant and actor come from the session context; keys minted only through `auth.create_api_key` (no app INSERT) | `tests/integration/test_audit_invitations.py` |
| Open redirect, bound values in logs, a stalled calc client, eval data visible to any admin | URL-resolved `next`; `hide_parameters`; calc read timeout and length checks; a platform-operator flag | `frontend/tests/unit/login.test.tsx`, `tests/integration/test_db_errors.py`, `tests/unit/agent/test_calc_service.py`, `tests/integration/test_m5_api.py` |

**Residual, known:**
- **Postgres can quote a value it rejects** (a failed cast, a duplicate key) in its own error text, even with `hide_parameters`. Scrubbing database error text in logs is planned for M14.
- **The CSP allows inline scripts** (Next's bootstrap). A nonce-based CSP is a later step. Nothing renders raw HTML, so this is defence in depth.
- **Cross-process run exclusivity** is a lock, not a lease. A dead process releases it, but a hung one holds it. The lease is M11.
- **Trusted proxies** default to the private ranges the compose network uses. A deployment with a different topology must set `FA_TRUSTED_PROXIES`.
- **Put a reverse proxy in front of the web container in production.** It must append the client address to `X-Forwarded-For` (Caddy and nginx do).
  - Next passes the header through, and the API takes the right-most untrusted hop.
  - Without such a proxy (local dev), a client can write that header itself. It can then dodge the per-IP limits, but the per-email ceiling (50 attempts in 15 minutes) still caps guessing, and it can't lock anyone else out. That is checked on the running stack: a forwarded `198.51.100.77` is what the audit log records.
- **Deferred minors from the M10 review:**
  - an oversized *chunked* body gets 400, not 413 (it is still cut off)
  - the CSRF check reads only the last Cookie header
  - an invitation to an email with no account can't be used (there is no sign-up)
  - pending approvals outlive a deleted conversation
