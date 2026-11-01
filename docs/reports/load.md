# Load test: the run caps under a burst (M11)

`make load` runs `backend/tests/integration/agent/test_load.py`. It fires 30 `/ask` requests at
the same moment, from two teams, at the API served by uvicorn over real HTTP. The LLM is
scripted to take 1 s per call, so runs overlap the way real ones do; no provider is called. A
prober hits `/health/ready` every 250 ms throughout.

Caps (defaults): 8 runs driven at once across all teams, 4 per team.

Machine: a laptop (Intel Core 7 240H, 16 threads); Postgres 16 in a testcontainer.

## Result (2026-11-01)

| | First run | After the fix |
|---|---|---|
| Admitted (200, run completed `done`) | **20**, over the cap | **8**, the cap |
| Refused, 429 `team_capacity` | 10 | 10 |
| Refused, 503 `capacity` | 0 | 12 |
| Refusals carrying `Retry-After` | 10 of 10 | 22 of 22 |
| Other statuses (5xx, timeouts) | none | none |
| Answered runs, wall time | p50 8.6 s, max 11.4 s | 6.3 s each |
| Readiness probes | 40, all 200, max 543 ms | 21, all 200, max 716 ms |

**What the first run found:** the capacity check counted live leases, and the run was
created after the check. Every request in the burst passed the check before any run existed, so
20 were admitted against a cap of 8.

**The fix** (migration 0026): admission is checked in the run's own insert transaction, under a
transaction-scoped advisory lock, counting runs that are driven *or queued*. The next admission
waits for the lock and sees the new run. A regular-suite test (`test_a_burst_cannot_overshoot_the_cap`)
keeps it fixed.

**Reading:**
- Over the caps, callers get a polite, retryable answer within milliseconds instead of queueing
  into pool timeouts.
- Readiness has its own connection, so it stays up while the app pool is busy. Its worst probe
  (716 ms) came during the burst's admission phase, under the 1 s bound the test asserts.
- This tests the admission path and the API under concurrency. It does not measure model
  latency: with a real model, runs are longer and the caps hold for longer, not differently.
