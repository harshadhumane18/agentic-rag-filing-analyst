# ADR-0004: Postgres job queue (SKIP LOCKED) instead of Redis/Celery

**Status:** Accepted (2026-10-26)

## Context
Ingesting about 380 filings, XBRL facts and team notes takes minutes to hours and must run in the background. The queue needs:
- retries with backoff
- crash recovery
- visibility per team
- idempotent enqueueing
- **no new infrastructure** ($0 budget, a one-command stack)

## Decision
A `jobs` table in the existing Postgres:
- **Claiming:** `UPDATE … WHERE id = (SELECT … FOR UPDATE SKIP LOCKED LIMIT 1)`. Concurrent workers never claim the same job (tested with 2 claimers over 20 jobs).
- **Leases:** each claim sets `lease_until`, and the worker heartbeats every `lease/3`. `jobs.reap()` re-queues jobs whose lease expired, which covers a worker killed with `kill -9`. A worker that lost its lease can no longer complete the job, because `complete`/`fail` check `locked_by`.
- **Retries:** exponential backoff `min(600s, 30s·2^(attempt-1))` until `max_attempts`, then `failed` with the last error kept.
- **Idempotent enqueue:** a unique `idempotency_key` (e.g. `filing:<accession>:<parser_version>`). Enqueueing twice returns the same job.
- **Privileges:**
  - State changes happen only through `SECURITY DEFINER` functions in schema `jobs`, executable only by `fa_worker`.
  - The API role (`fa_app`) can enqueue and read jobs, but can't claim, complete or alter them.
  - RLS shows a team its own jobs plus public (corpus) jobs.
- **Graceful shutdown:** on SIGTERM the worker stops claiming and gives in-flight jobs `FA_WORKER_GRACE_S` (default 30s) to finish. It then cancels them and releases them back to the queue.

## Consequences
- **Positive:** no Redis or broker to run, secure or back up. Job state is transactional with the data it describes, and visible through SQL and the API. Exactly the same RLS model as everything else.
- **Negative:** throughput is limited by Postgres polling (about 1s per idle slot). That's ample here, since there are hundreds of jobs and each one is CPU-bound for seconds. At tens of thousands of jobs per minute we would move to LISTEN/NOTIFY, or a broker.
- **Negative:** handlers must be idempotent because a job can run more than once (lease expiry). Ingestion guarantees this with content hashes and per-document transactions (Task 11).
