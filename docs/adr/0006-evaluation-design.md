# ADR-0006: Evaluation design: stable locators, code-first grading, pinned and resumable runs

**Status:** Accepted (2026-10-27)

## Context
The project claims accuracy, and claims need numbers a reviewer can reproduce. The constraints:
- **$0 budget.** Groq's free tier allows 8K tokens/min and 200K tokens/day per model. A full run is about 375K tokens.
- **Re-chunking is expected:** M3 compared three chunking strategies.
- **A small golden set:** 143 questions.

## Decision
1. **Gold evidence uses stable locators, not chunk ids.** Each question cites evidence in one of three forms, and gold chunks are resolved per strategy at scoring time, so re-chunking never invalidates the golden set:
   - an XBRL fact: company, concept, period
   - a filing section plus a verbatim quote
   - a team note: team and title

   A fact is located in **every ingested filing that reports it**, at the table's scale (and scale 1 for per-share values). A first version used only the latest filing, which usually sits outside the corpus; that fix took numeric gold coverage from 22 to 80 of 82.
2. **Tolerances:** relative 0.5% for amounts, ±0.1 percentage points for percentages, after unit and scale normalisation ("$391.0 billion" = "391,035 (in millions)").
3. **Code grades what code can; an LLM judge grades the rest:**
   - **Code:** numbers (numeric match), abstentions, and leaks (marker strings).
   - **LLM judge:** free-text and team-note answers, plus a stable 30% sample of numeric answers.
   - **Calibration:** that numeric sample measures the judge against exact truth (Cohen's κ). A second judge from a different model family re-grades 25% of the sample.
4. **Tiers and quota:**
   - **Retrieval tier:** no LLM; it drives the M3 benchmark.
   - **Smoke tier:** 20 questions with recorded responses; the CI gate.
   - **Full tier:** every question.

   Batch jobs wait out per-minute limits (`FA_LLM_MAX_RETRY_WAIT_S=65`). Rate limits never trip the circuit breaker.
5. **Pinned, resumable runs:**
   - A run pins one model per role at start (`--pin ROLE=PROVIDER/MODEL`).
   - Every question is checkpointed, and a run with the same id resumes after a quota pause or a crash.
   - The config hash refuses a resume if the pipeline, golden set or pins changed.
   - A judge response the provider rejects as invalid JSON is recorded as an error, never a crashed run.
6. **The 2026-10-27 baselines** (naive and hybrid) answered with **`qwen2.5:7b-instruct` on the local GPU**, judged by `gpt-oss-20b` (Groq), with `qwen2.5` as the secondary judge. The production answer model (`gpt-oss-120b`) had used up its daily quota that day. Both pipelines use the same models, so the comparison is fair. Absolute scores are for a 7B answer model, not the production one.

## Consequences
- **The confidence intervals are wide** at n=143 (per type n≈24–30). Only differences whose intervals don't overlap are claimed as real. *Superseded 2026-11-02 by [ADR-0015](0015-paired-eval-statistics.md): comparisons are paired (Δ, paired CI, McNemar p, MDE).*
- **Judge calibration is measured:**
  - naive run: agreement with numeric truth 0.92 (κ 0.47, n=24)
  - hybrid run: 0.96 (κ 0.83, n=24)
  - primary vs secondary judge: 1.00 on 6 sampled questions
- **Human review is still needed:** the owner's 20-answer spot check (M8) measures judge-vs-human agreement.
- **Reports:** [naive retrieval](../reports/eval/2026-10-27-naive-retrieval.md), [naive full](../reports/eval/2026-10-27-full-naive.md), [hybrid full](../reports/eval/2026-10-27-full-hybrid.md).
