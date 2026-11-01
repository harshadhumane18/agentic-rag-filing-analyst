# Hybrid retrieval vs naive baseline (full tier)

Same 143 questions, answer model and judges for both runs:
- **Answers:** `qwen2.5:7b-instruct` on the local GPU.
- **Judge:** `gpt-oss-20b`, with code grading numbers and abstentions.

The **hybrid** pipeline uses the M3 defaults ([ADR-0008](../../adr/0008-retrieval-stages.md)): vector search + metadata filters. Values are point estimates with 95% intervals.

| Metric | Naive | Hybrid | Δ |
|---|---|---|---|
| Retrieval hit@10 (n=112) | 0.11 [0.06, 0.18] | **0.26 [0.19, 0.35]** | **+0.15** (intervals don't overlap) |
| Correct (n=143) | 0.27 [0.21, 0.35] | 0.34 [0.26, 0.42] | +0.07 (overlapping) |
| Numeric accuracy (n=82) | 0.02 [0.01, 0.08] | 0.09 [0.04, 0.17] | +0.07 (overlapping) |
| Faithfulness (judged) | 0.72 [0.60, 0.82] | 0.57 [0.44, 0.69] | −0.15 (overlapping) |
| Abstention precision | 0.29 | 0.42 | +0.13 |
| Abstention recall (n=27) | 0.93 | 0.96 | +0.03 |
| Leak rate (n=3 probes) | 0.00 | 0.00 | — |

**By type (correct):**

| Type | Naive | Hybrid |
|---|---|---|
| lookup | 0.07 | 0.23 |
| calculation | 0.00 | 0.00 |
| comparison | 0.00 | 0.00 |
| narrative | 0.41 | 0.48 |
| team note | 0.30 | 0.40 |
| unanswerable | 0.96 | 1.00 |

**Reading it honestly:**
- **Metadata filters fix retrieval**, and that's the one difference that is clearly real (the intervals don't overlap). Answers improve too, but at n=143 the gain is within noise.
- **Calculation and comparison questions stay at 0** for both pipelines. A single answer call can't compute growth, margins or cross-company differences reliably. That's the job of the M4 agent's `calculate` tool and per-company fact lookups.
- **Faithfulness dipped.** With more relevant numbers in context, the 7B model attempts more figures it can't fully support. M4's claim verification removes unsupported claims before an answer is shown.

**Runs:** naive `3747bff0`, hybrid `b9ab32f4`. Full reports: [naive](2026-10-27-full-naive.md), [hybrid](2026-10-27-full-hybrid.md).
