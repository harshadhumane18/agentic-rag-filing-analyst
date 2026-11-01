# ADR-0009: LangGraph for orchestration only

**Status:** Accepted (2026-10-27)

## Context
The agent needs a bounded plan → act ⇄ tools → verify loop, a durable checkpoint after every step (kill-and-resume is a required demo), and human-in-the-loop interrupts for side effects. We already have our own `LlmClient` (routing by data class, pins, retries, accounting), retrieval, facts and a sandboxed calculator.

## Decision
- **We use LangGraph for orchestration:**
  - `StateGraph` for the node graph
  - the Postgres checkpointer
  - `interrupt`/`Command` for approvals
- **We use no LangChain model, tool or prompt wrappers.** Nodes call our own `LlmClient` and a typed tool `Registry` directly.
- **State is JSON-shaped** (evidence as dicts, answers as dumps), so checkpoints are portable and inspectable.
- **Checkpoints are written synchronously:** `durability="sync"`. LangGraph 1.x defaults to writing a step's checkpoint in the background while the next step starts. In our kill test that lost the last completed step about 1 time in 6 (the resumed run re-did an LLM call). With `sync`, 10 of 10 runs passed.
- **Our migration owns the checkpointer's schema.** It runs LangGraph's own migration list under the owner role, because the app role has no DDL. Postgres checks CREATE rights even for `CREATE TABLE IF NOT EXISTS`, so `setup()` can't run as the app.
- **Checkpoints are RLS-protected by run ownership:** a row is visible only when its `thread_id` is a run the current user owns. Each run gets its own connection carrying the user's identity, reset when it returns to the pool.
- **An interrupt re-runs its node on resume,** so approval is split into two nodes:
  - `request_approval` records the request, exactly once
  - `await_approval` only pauses

## Consequences
- **Swappable:** the LLM provider, retrieval and tools are swappable without touching the graph.
- **Debuggable:** every node is a plain async function, unit-tested with a scripted LLM and an in-memory checkpointer.
- **Cost of sync checkpointing:** one checkpoint write sits on the critical path of each step. That's negligible next to an LLM call.
