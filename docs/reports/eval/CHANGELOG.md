# Eval changelog

Every published number, what it moved to, and why. Grader changes and system changes are listed separately, so a reader can tell "measured differently" from "works differently".

## 2026-11-26: freeze, golden v2 test split

The first run on the held-out test split of golden v2 (543 questions: dev 147, test 396, split by a hash of the id).
Not comparable with the v1 numbers below: new question set, new answer model, new grader rules.
Full table against the bar: [2026-11-26-test-final.md](2026-11-26-test-final.md).

- **Runs:** agent `137443fa` (388 questions, 386 scored, 2 run errors counted as incorrect) and team notes `43d1c43c`
  (8 questions). Answer model `nvidia/nemotron-3-ultra-550b-a55b` (team notes: `groq/openai/gpt-oss-120b`, since
  NVIDIA may not see private data); judges `groq/qwen/qwen3.8-27b` and `groq/openai/gpt-oss-120b`.
- **Results:** correct 0.81 [0.76, 0.84] (n=388), accuracy when answered 0.99 [0.97, 1.00] (n=280), faithfulness
  0.99 [0.95, 1.00] (n=119), lookup 0.61 [0.52, 0.70] (n=101), narrative 0.21 [0.09, 0.43] (n=19), hit@10 0.10
  [0.07, 0.14] (n=308), latency p95 90.0 s (n=350). Must-hit bars met: 9 of 15.

**Grader changes (measured differently), all chosen on dev before the test run:**
- The judge gets `max_tokens=2000` (`9a2eb9a`), so long reasoning replies are no longer cut off.
- A change's sign is read from its words or a minus sign: "decreased by 5.61%" grades as −5.61 (`8d2ece4`).
- "per share" before a figure marks it as per share (`6fd0315`); stored dev answers re-scored with `scripts.evals rescore`.

**System changes (works differently):**
- Verified decreases are kept as signed changes (`472b815`, Task 3); verifier: figure-only windows, company-name digits,
  "N weeks ended", ratios as percent (`2c218cf`).
- Cross-encoder reranker on the GPU only (`62da289`); CPU default stays off.
- Growing retry waits and per-model pacing for the free endpoints (`1017cde`, `6808faa`, `4b8794f`).
- Smoke gate re-recorded with the new pins, in two parts (main, team notes); floors reset by the file's own rule (`2f96fb7`).

## 2026-11-02: M11 context management (tokens per question)

M11 Task 4 stubs old tool rounds in the prompt, reuses ids for repeated evidence and caps the
prompt. This full agent run checks what that saves and that correctness holds. Same golden set,
answer model (`qwen2.5:7b-instruct`, local GPU), judges and pins as the M9 run. No grader change.
Run `9fd7ba9d` ([report](2026-11-02-full-agent-m11.md)), prompt version `3c1bea95e236`, against
M9's `dc4b4d80`.

| Metric | M9 (2026-11-01) | M11 (2026-11-02) |
|---|---|---|
| Tokens per question, mean | 10,047 | **9,030** (−10%) |
| Tokens per question, median | 8,907 | 8,915 |
| Input tokens per live model call | 2,477 | **1,841** (−26%) |
| Correct (n=143) | 0.36 [0.28, 0.44] | 0.38 [0.30, 0.46] |
| Numeric accuracy (n=82) | 0.26 [0.17, 0.36] | 0.28 [0.19, 0.39] |
| Accuracy when answered | 0.53 (n=49) | 0.57 (n=51) |
| Faithfulness (judged, n=58) | 0.91 [0.81, 0.96] | 0.88 [0.77, 0.94] |
| Citation precision | 0.44 (n=51) | 0.38 (n=53) |
| Abstention recall (n=27) | 0.93 | 0.93 |
| Run errors | 1 (`comparison-012`) | 1 (the same) |

**Reading:**
- **The savings are in the long runs.** The mean falls 10% and the median doesn't move: short
  runs have no old tool rounds to stub. Each prompt the model actually reads is a quarter shorter.
- **Correctness held** (the plan's condition): every change is within one or two answers and well
  inside the intervals. Faithfulness is two answers lower (51 of 58 vs 53) and citation precision a
  few citations lower; neither is distinguishable from run-to-run noise at this n, and both are
  watched in the next re-baseline.
- **Latency isn't comparable between these runs.** The M9 run found most of its model calls in
  the response cache (586 cache hits, 173 live calls). The new prompts miss it more often (499
  hits, 328 live), and the run was resumed after the machine restarted overnight. The report's
  latency line covers only the 13 questions with no cache hit. Per live call, the local model was
  faster (6.6 to 7.7 s vs 8.2 s), as expected from shorter prompts.

## 2026-11-01: M9 re-baseline (correctness of answers and of measurement)

Same golden set (v1, 143 questions), same answer model (`qwen2.5:7b-instruct`, local GPU) and same judges as 2026-10-27. Branch `m9-correctness`.

### Headline numbers

| Pipeline | Metric | 2026-10-27 | 2026-11-01 |
|---|---|---|---|
| Agent | Correct | 0.42 [0.34, 0.50] | **0.36 [0.28, 0.44]** |
| Agent | Numeric accuracy | 0.32 [0.23, 0.42] | **0.26 [0.17, 0.36]** |
| Agent | Faithfulness | 0.95 [0.86, 0.98] | **0.91 [0.81, 0.96]** |
| Agent | Comparisons correct | 0.33 | **0.12** |
| Hybrid | Correct | 0.34 | 0.30 |
| Hybrid | Faithfulness | 0.57 | 0.72 |
| Naive | Correct | 0.27 | 0.24 |
| Naive | Faithfulness | 0.72 | 0.62 |
| Retrieval | hit@10, filters (default) | 0.29 (n=112) | 0.30 (n=108) |
| Retrieval | hit@10, vector only | 0.14 | 0.14 |
| Follow-ups | Rewrite accuracy | 15/16 | 15/16 |
| NLI | Threshold | 0.5 (default) | **0.6 (calibrated)** |

New metrics: coverage (answered, of answerable), accuracy when answered, evidence recall@10, run errors, unscorable-retrieval list, and cost at list prices. Latency now excludes cache hits.

### Grader changes (measured differently)

1. **Numbers are graded on the answer's final claim only** (`e6b92fd`). Before, any figure anywhere in the prose could match, so an answer that listed inputs or a nearby figure could pass. This is the main reason agent numeric accuracy fell 0.32 → 0.26.
2. **Comparisons must name the right company** ("which had higher…"). Agent comparisons fell 0.33 → 0.12. Together with change 1 (graded on the final value), this is the stricter test. The v1 answers have no marked final value or leader, so they can't be re-graded to split the drop between grader and system exactly.
3. **Errors count as wrong and unanswered, never as refusals** (`e6b92fd`, `18a813e`).
4. **Gold evidence matching is rounding-aware** (`1f6efc2`). EPS 6.08 used to "match" tables of contents and a $0.00001 par value. A comparison needs every company's evidence, and is *unscorable* (n 112 → 108) when one side's evidence can't be located (`18a813e`). Effect on hit@10: at most 0.04 per row. The inflation was real but rare in this set.
5. **The config hash includes a corpus fingerprint** (`f78598b`): re-ingestion can't be resumed into an old run.

### System changes (works differently)

1. **Numeric verification checks meaning, not just digits** (`445fc33`, `fe990ee`, `18a813e`). Metric, fiscal year, unit, table scale and direction must agree with the cited fact, calculation or passage. Form and period tokens ("10-K", "Q3") and dates are no longer read as claimed figures. The faithfulness change (0.95 → 0.91) is well inside both intervals, so it is not a measurable change.
2. **NLI** runs off the event loop, rejects contradictions, checks numeric claims with masked numbers, and uses a calibrated threshold of 0.6 (`555b464`, `4eb8195`, ADR-0010).
3. **The calculator accepts only figures that appear in the passage as written** (`845856c`, `18a813e`).
4. **LLM outputs are schema-constrained** with one repair and one truncation retry (`d486908`). The schema now asks for claims *before* the abstain decision (`d6d805a`). The first re-baseline run had it the other way round, and the local model abstained on evidence it had (47 vs 14 such abstentions); that run is superseded.
5. **"Partial answer"** when a computation was asked for but only its inputs were verified (`db6904c`): 10 agent answers.
6. **The baselines' answers are their claims only** (`d486908`). Naive and hybrid used to return free prose alongside the claims; now the answer text is the joined claim texts, so all three pipelines are graded on the same thing. This moves the baselines' judged faithfulness in both directions (hybrid 0.57 → 0.72, naive 0.72 → 0.62) and makes them comparable with the agent.

### Runs

| Run | Id |
|---|---|
| Agent, full | `dc4b4d80-256f-429e-85f6-12b297bec314` |
| Hybrid, full | `6a9dd223-f02f-430c-9a8d-060ba784a8c0` |
| Naive, full | `ec77a48d-5dfa-4d0b-bd72-146b1ba563b6` |
| Retrieval benchmark | [2026-11-01-retrieval-benchmark.md](2026-11-01-retrieval-benchmark.md) |
| NLI calibration | [nli-calibration.md](nli-calibration.md) |
| Superseded (abstain-first schema) | agent `dd6391bf`, hybrid `e847ff00`, naive `7f490ae8` |
