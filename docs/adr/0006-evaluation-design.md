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

## Addendum (2026-11-02, M12): golden v2, the key-point judge, judge families
- **Golden v2** (`backend/evals/golden/v2/`, 543 questions):
  - 152 each of lookup, calculation and comparison, from XBRL and stratified by sector, in
    analyst phrasing;
  - v1's narrative, team-note and unanswerable sets carried over, with v1's fixed "fiscal 2026"
    questions replaced by questions a year past each company's latest data and the calendar;
  - a frozen 30/70 dev/test split by id hash. Tuning happens on dev; reports come from test.
    The numeric test strata have n = 101–118 (a 95% CI within ±10 pp).
  - v1 stays as it was, so its runs remain reproducible. v1 and v2 numbers are not comparable.
- **Comparisons are paired** ([ADR-0015](0015-paired-eval-statistics.md)).
- **Narrative and team-note answers are judged point by point:**
  - one boolean per expected key point, with two anchored examples in the prompt;
  - correct means coverage ≥ 0.6, and `key_point_coverage` is reported.
  - Numeric answers stay code-graded. A 30% sample of them is still judged, to measure the
    judge against exact truth.
- **Judges come from another model family than the answer model.** An eval run refuses the
  same family unless `--allow-same-family` is passed, and the report then says so. v1's runs
  used qwen as the secondary judge of qwen answers. v2 runs use gpt-oss-20b and gpt-oss-120b.
  - Updated 2026-11-22: the freeze-phase v2 runs answer with NVIDIA Nemotron 3 Ultra
    (`nvidia/nemotron-3-ultra-550b-a55b`) and are judged by Qwen (`groq/qwen/qwen3.8-27b`) and
    `groq/openai/gpt-oss-120b`. Team-note questions run separately, answered by `gpt-oss-120b`,
    so that run passes `--allow-same-family` for its second judge and says so. See ADR-0003's
    2026-11-22 addendum.
- **Circularity:** `scripts.evals crosscheck` looks for every numeric question's XBRL inputs in
  the filing's printed tables. It is a machine check:
  [report](../reports/eval/crosscheck-v2.md): 399 of 456 confirmed, and no disagreement found.
- **Human calibration is the owner's and is pending:** the 40-answer numeric hand check
  (`scripts.evals handcheck`) and 40 judge-calibration labels on narrative and team-note answers
  (the Review page's "Judge calibration" sample). Reports print "pending (k of 40)" until the
  labels exist, and never claim more than what was labelled.
