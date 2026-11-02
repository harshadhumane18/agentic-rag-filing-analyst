# Production deployment path

How this would run beyond a laptop. This is documentation only: the repository ships the local Docker Compose stack. Everything below reuses the same images and settings.

## Shape

```
            ┌──────────── TLS (load balancer / ingress) ────────────┐
 browser ──►│ web (Next.js, N replicas) ──/api/*──► api (FastAPI, N) │──► managed Postgres 16 + pgvector
 MCP client ─────────────── /mcp (API key) ───────►┘                 │       (RLS, PITR backups)
            └───────────────────────────────────────────────────────┘
                     worker (M replicas) ── SEC EDGAR, model files
                     calc sandbox (internal network only)
                     OTLP collector ──► trace backend · Prometheus ──► alerts
```

## Database
- **Managed Postgres 16 with the `vector` extension** (AWS RDS / Aurora, GCP Cloud SQL, Azure Flexible Server, or Neon/Supabase), with automated backups and point-in-time recovery.
- **Run migrations as a one-shot job** before each rollout (`alembic upgrade head`, the `migrate` service today), using the owner role. The API and worker never get owner credentials.
- **Roles:** `fa_app` (API, RLS-bound) and `fa_worker` (ingestion and evals). Rotate their passwords through the secrets manager.
- **Connection pooling:** PgBouncer in **session** mode, or none. The agent's checkpoints set `app.tenant_id` / `app.user_id` per session (`set_config(..., false)`), which transaction pooling would break.

## Compute
- **api:** stateless apart from in-flight agent runs, which resume from Postgres checkpoints after a crash (a sweep at startup marks orphaned runs resumable). Scale horizontally behind the load balancer; SSE needs a proxy timeout of at least the agent's 90 s budget.
- **worker:** scale by queue depth (`jobs` rows `queued`). The `SKIP LOCKED` lease makes any number of workers safe. GPU nodes are optional (embedding is about 40× faster).
- **calc:** a separate deployment on a network with no egress. Keep it read-only and non-root, and set CPU/memory limits as in Compose.
- **web:** stateless; a CDN can serve `/_next/static`.
- **Kubernetes mapping:** each service becomes a Deployment.
  - `migrate` is a pre-upgrade Job (a Helm hook).
  - `calc` gets a NetworkPolicy denying egress, plus `readOnlyRootFilesystem`, `runAsNonRoot` and `capabilities.drop: [ALL]` (also for api and worker).
  - Probes: `/health/live` for liveness, `/health/ready` for readiness.

## Secrets and configuration
- **All settings are `FA_*` environment variables** (typed in `config.py`; `.env.example` documents each one).
- **In production they come from a secrets manager** (AWS Secrets Manager, GCP Secret Manager, Vault) through the platform's secret injection. Never bake them into images.
- **Set `FA_COOKIE_SECURE=true` behind TLS.**
- **LLM keys:** for real traffic, use paid tiers with data-retention terms that allow private data. Keep `allows_private` in `config/llm.yaml` accurate: it is the only thing that keeps team data away from providers that may train on it.

## Models
- **Bake the embedding, reranker and NLI models into the images** (or an init container that fills a read-only volume), then set `read_only: true` with a tmpfs `/tmp`. See `docs/hardening.md`.

## Observability
- **Traces:** OTLP to a collector, then any backend (Phoenix, Langfuse, Tempo, Honeycomb). Set `FA_OTEL_EXPORTER_OTLP_ENDPOINT`.
- **Metrics:** scrape `api:8000/metrics` from inside the cluster only. The web origin doesn't proxy it.
- **Suggested alerts:**
  - `fa_http_requests_total{status=~"5.."}` rate
  - p95 of `fa_http_request_seconds`
  - `fa_llm_fallbacks_total` rate (primary provider degraded)
  - `fa_llm_cost_usd_total` daily increase
  - `fa_guard_blocks_total{reason="prompt_injection"}` spikes
- **Logs** are JSON with request and trace ids. Ship them to the platform's log store.

## Backups and recovery
- **Database:** managed PITR plus a nightly logical dump of the schema and RLS policies for audit.
- **Note uploads** (`/data/notes`): object storage with versioning. The DB keeps the extracted text, so re-ingestion is possible.
- **Restore drill:** restore into a staging project, run `make test` integration suites against it, then run the RLS suite.

## Rollout checklist
1. CI is green: lint, types, tests, the retrieval eval, the cached smoke-eval gate, Docker builds and the secret scan.
2. Build and scan images (Trivy); push them by digest.
3. Run the migration job.
4. Roll out the api, then the worker, then web.
5. Smoke test: log in, ask a cached question, run `make security-report` against staging.


## Client addresses (M10)

Put a reverse proxy (Caddy, nginx, a cloud load balancer) in front of the web container that appends the client address to `X-Forwarded-For`. The API believes that header only from `FA_TRUSTED_PROXIES` (default: private ranges). It uses the address for the sign-in limits and the audit log.

## Upgrading to M11 (run leases)

Stop every pre-M11 API process before starting M11 ones; don't roll across this version. Old
processes drive runs without a lease, and a new process's executor treats a `running` run with
no lease as orphaned and takes it over, so the run would be driven twice. The order is: stop
the old processes, apply migrations 0021–0027, start the new ones. (Applying 0024 under old
processes is unsafe too: its 30 s idle-in-transaction limit would cut the old code's
conversation summary, which held a transaction across an LLM call.) Runs interrupted by the
stop are picked up automatically if they are less than an hour old.
