# ADR-0012: OpenTelemetry traces to Arize Phoenix (not Langfuse) in the observability profile

**Status:** Accepted (2026-10-28)

## Context
- The spec (§14) asks for OpenTelemetry tracing exported to self-hosted Langfuse, and already allows swapping the backend "if resources are tight".
- Self-hosted Langfuse v3 needs its own Postgres, ClickHouse, Redis and object storage: four extra services.
- The development machine is a laptop. During ingestion it was already CPU-bound, to the point where the desktop stopped responding.

## Decision
- **Instrumentation stays plain OpenTelemetry:**
  - FastAPI server spans
  - one `agent.run` span per run
  - one `agent.<node>` span per graph step
  - `gen_ai.*` attributes on every LLM call
  - an `eval.question` span carrying `fa.question_id`
- **The `observability` Compose profile runs Arize Phoenix:**
  - one container, pinned (`version-20.25.0-nonroot`), non-root
  - it receives OTLP/HTTP at `/v1/traces` and serves its UI on `:6006`
  - `make up-observability` starts it and points the api and worker at it
- **Metrics are separate from traces:** a Prometheus `/metrics` endpoint on the API port.
- **Health and metrics probes are excluded from tracing.**

## Consequences
- **Switching to Langfuse is configuration, not code:** set `FA_OTEL_EXPORTER_OTLP_ENDPOINT` to Langfuse's OTLP endpoint (`/api/public/otel`).
- **Phoenix keeps traces in memory** (no volume): they are for inspection and demos, not retention. A production deployment would use a managed backend; see `docs/deployment.md`.
- **Tracing is off by default** (no endpoint), so the core stack stays as light as before.
