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
