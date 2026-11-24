# ADR-0008: Retrieval defaults: vector search + metadata filters

**Status:** Accepted (2026-10-27)

## Context
M3 built a composable retriever. Every stage can be switched on or off:
- deterministic metadata filters (company, fiscal year, period, section)
- Postgres full-text keyword search fused with vector search by reciprocal rank fusion
- a CPU cross-encoder reranker
- query rewriting (rules or LLM)

The budget is **p95 retrieval latency ≤ 1.5 s on CPU**.

The decision rule was fixed before measuring: a stage is on by default only if **hit@10 improves with non-overlapping 95% CIs**, or improves by **≥ 2pp while adding < 200 ms p95**. *Superseded 2026-11-02 by [ADR-0015](0015-paired-eval-statistics.md): the paired CI must exclude 0; M13 re-decides the stages under that rule.*

## Measurements
The benchmark uses the v1 golden set (n=112 questions with gold evidence), k=10, measured on CPU. Rows are cumulative. Full table and run ids: [benchmark report](../reports/eval/2026-10-27-retrieval-benchmark.md).

| Row | Stage | hit@10 | p95 | Verdict |
|---|---|---:|---:|---|
| 1 | vector only | 0.14 [0.09, 0.22] | 49 ms | baseline |
| 2 | + metadata filters | 0.29 [0.22, 0.38] | 39 ms | **on**: +15pp at no latency cost |
| 3 | + keyword (RRF) | 0.29 [0.22, 0.38] | 337 ms | off: +0pp, +298 ms |
| 4a | + rerank, MiniLM-L6 | 0.31 [0.23, 0.40] | 1.2 s | off: +2pp but +882 ms |
| 4b | + rerank, bge-reranker-base | 0.38 [0.30, 0.48] | 6.8 s | off: +9pp but 4.5× the latency budget |
| 5 | + rules rewrite | 0.30 [0.23, 0.39] | 1.3 s | off: −1pp |
| 6 | + LLM rewrite | 0.30 [0.23, 0.39] | 5.5 s | off: −1pp, +4 s |

## Decision
`config/retrieval.yaml` sets the defaults to **vector search + metadata filters** on `section_tables`. Keyword search, reranking and rewriting stay available as options; they aren't deleted.

## Consequences
- **Metadata filters are the stage that matters.**
  - They double recall at no cost: without them, 175K chunks across 32 companies swamp a question about one company and year.
  - The agent (M4) should still pass explicit filters when it knows them.
- **The bge reranker is the largest remaining gain** (+9pp). It's ruled out only by CPU latency. On the GPU worker it's likely affordable. The next measurement is `benchmark --rows 4b` on the GPU image, and it should be enabled if p95 fits the budget.
- **Keyword search didn't help** on this golden set. The numeric questions name metrics in words that rarely match table text, and narrative questions are well served by vector search. It stays available for exact-term lookups (tickers, defined terms).
- **The comparison is reproducible:** `python -m filing_analyst.scripts.evals benchmark`. Every row is a stored eval run.

## Addendum (2026-11-25, freeze phase): the reranker on a GPU
- The measurement this ADR asked for, on golden v2 dev (retrieval tier, 115 scorable questions, paired
  with run `f22a57f9`, no LLM): bge-reranker-base, top 30, on an RTX 4050 laptop GPU: hit@10 0.19 → 0.23,
  **+0.03 [−0.03, +0.10]** (run `7f4bfa3d`; 10 gained, 6 lost), hit@5 0.10 → 0.18 (+0.09 [+0.01, +0.17]).
  Retrieval p95 24 → 648 ms (+624 ms), 145 questions, warm database, two rounds.
- The owner's rule (hit@10 improves and p95 grows by at most 1 s) is met by the point estimate; the interval
  includes 0, so the gain is not shown to be real. The +9pp above was golden v1, not comparable.
- It is on only with a GPU (`config/retrieval.gpu.yaml`, set for the worker by `docker-compose.gpu.yml`).
  Without one: CPU top 15 gives hit@10 0.23 (+0.03 [−0.03, +0.10], run `9bd18e5d`) at p95 28 → 3,192 ms,
  so `retrieval.yaml` keeps it off.
- Keyword search (BM25) was not re-measured.
