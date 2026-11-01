# ADR-0007: `section_tables` chunking for the whole corpus

**Status:** Accepted (2026-10-27)

## Context
M1 chunks the 8 big-tech companies three ways so the choice could be measured rather than assumed:
- **`fixed`:** fixed-size windows that ignore filing structure.
- **`section`:** chunks within each Item section.
- **`section_tables`:** like `section`, but every financial table is its own chunk, with a deterministic caption and summary.

The other 24 companies use `section_tables` only.

The M3 benchmark compared the strategies on the big-tech questions using the best measured retrieval configuration (filters + keyword + bge-reranker-base). Results are in [the benchmark report](../reports/eval/2026-10-27-retrieval-benchmark.md).

## Measurements

| Comparison | n | `fixed` hit@10 | `section` hit@10 | `section_tables` hit@10 |
|---|---:|---:|---:|---:|
| All big-tech questions with gold evidence (unpaired) | 3 / 9 / 37 | 0.67 | 0.67 | 0.38 |
| Questions with gold under all three strategies (paired) | 3 | 0.67 | 0.67 | 0.67 |
| Questions with gold under `section` and `section_tables` (paired) | 9 | — | 0.67 | 0.67 |

- The unpaired row is **not** a fair comparison: each strategy is scored on different questions. The lower `section_tables` figure comes from its 28 extra numeric questions, which are harder.
- On paired questions, hit@10 is identical. MRR favours `section` (0.52 vs 0.43, n=9), well within noise.
- **28 of the 37 scorable questions can only be scored under `section_tables`.** Their gold evidence is a specific financial table, and only `section_tables` keeps a table as one addressable chunk. The other strategies split tables across text windows.

## Decision
Use **`section_tables`** everywhere.
- It loses nothing measurable where the strategies can be compared.
- It's the only strategy whose table chunks can be cited as evidence for the numeric questions that make up most of the workload.
- No backfill of another strategy is needed (M3 Task 9: not needed).

## Consequences
- The big-tech `fixed` and `section` chunks stay in the database as the comparison set; retrieval filters by strategy, so they don't affect answers.
- The sample sizes are small. If a larger narrative question set is added later, rerun the paired comparison (`benchmark`) before changing strategy.
