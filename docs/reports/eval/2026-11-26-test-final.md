# Test split results against the bar (golden v2, test)

This is the full record: every metric in the bar (FREEZE-PLAN.md section 2, frozen before the test run) with its value,
95% CI, n, and whether it was met. Files: [agent report](2026-11-26-test-agent.md),
[team-note report](2026-11-26-test-teamnote.md), [failure analysis](2026-11-26-test-failures.md).

- **Main run** `137443fa-8a24-42a4-b090-4dae5a2a78f1`: agent pipeline, 388 questions (test split without team notes),
  386 scored and 2 run errors (`lookup-070`, `narrative-006`; counted as incorrect, not asked again). Pins: reasoning
  `nvidia/nvidia/nemotron-3-ultra-550b-a55b`, judge `groq/qwen/qwen3.8-27b`, judge_secondary `groq/openai/gpt-oss-120b`.
  2026-11-25 19:46 → 2026-11-26 01:01 UTC; 6 pauses (5 NVIDIA timeouts, 1 crash on an NVIDIA 400), each resumed with the
  same run id.
- **Team-note run** `43d1c43c-7e5d-42dd-83ef-ab4157eb1958`: 8 private team-note questions, all scored. NVIDIA may not see
  private data, so reasoning is `groq/openai/gpt-oss-120b` with the same judges (`--allow-same-family`: the secondary
  judge shares the answer model's family).
- Providers used (llm_calls over both runs): nvidia and groq only.
- Image `filing-analyst-backend:exam` built from commit `2f96fb7`; `retrieval.gpu.yaml` sha256 `819ce127feac…e696`
  (reranker on, CUDA), `llm.eval.yaml` `fe626f2bbb74…2e7b` (NVIDIA 20 requests/min).
- Rates are Wilson 95% intervals, means are bootstrap (from `scripts.evals report`). "Met" compares the point value
  with the bar; the last column says whether the whole 95% CI is on the right side of the bar.

## Main run (388 questions) against the bar

| Metric | Must hit | Impressive | Test [95% CI] (n) | Must hit | Impressive | CI clear of Must hit |
|---|---|---|---|---|---|---|
| Faithfulness | 0.93 | 0.97 | 0.99 [0.95, 1.00] (n=119) | met | met | yes |
| Cross-team leak | 0 | 0 | 0 leaks in 2 probes (team-note run; leak_rate 0.00 [0.00, 0.66]) | met | met | — (n=2) |
| Accuracy when answered | 0.80 | 0.90 | 0.99 [0.97, 1.00] (n=280) | met | met | yes |
| Correct overall | 0.60 | 0.70 | 0.81 [0.76, 0.84] (n=388) | met | met | yes |
| Numeric accuracy | 0.60 | 0.75 | 0.82 [0.77, 0.86] (n=333) | met | met | yes |
| Lookup correct | 0.80 | 0.90 | 0.61 [0.52, 0.70] (n=101) | **not met** | not met | no |
| Calculation correct | 0.55 | 0.70 | 0.86 [0.78, 0.91] (n=114) | met | met | yes |
| Comparison correct | 0.50 | 0.65 | 0.96 [0.90, 0.98] (n=118) | met | met | yes |
| Narrative correct | 0.50 | 0.60 | 0.21 [0.09, 0.43] (n=19) | **not met** | not met | no |
| Citation precision | 0.70 | 0.80 | 0.31 [0.25, 0.36] (n=280) | **not met** | not met | no |
| hit@10 | 0.45 | 0.55 | 0.10 [0.07, 0.14] (n=308) | **not met** | not met | no |
| Abstention recall | 0.90 | 0.95 | 1.00 [0.90, 1.00] (n=36) | met | met | yes (lower bound equals the bar) |
| Abstention precision | 0.60 | 0.75 | 0.34 [0.26, 0.43] (n=106) | **not met** | not met | no |
| Latency p95 | ≤ 20 s | ≤ 12 s | 90.0 s (p95 of 350 questions without a cache hit; p50 36.8 s) | **not met** | not met | — |
| Agent vs hybrid (paired), measured on **dev, pre-tuning** | CI above 0 overall | CI above 0 on every type | correct +0.49 [+0.39, +0.59] (n=143, dev, re-scored) | met | **not met** (narrative −0.12 [−0.50, +0.25], n=8; unanswerable +0.00 [+0.00, +0.00], n=14) | — |

Met: 9 of 15 Must-hit bars (faithfulness, cross-team leak, accuracy when answered, correct overall, numeric accuracy,
calculation, comparison, abstention recall, agent vs hybrid). Not met: 6 (lookup, narrative, citation precision,
hit@10, abstention precision, latency p95).

Not part of the bar, for context: coverage 0.80 [0.75, 0.83] (n=352); unanswerable correct 1.00 [0.90, 1.00] (n=36).
Correct over all 396 test questions (main 313 of 388 + team notes 2 of 8): 0.795 [0.753, 0.832] (Wilson, computed
from the two runs' counts).

## Team-note run (8 questions)

correct 0.25 [0.07, 0.59] (n=8); faithfulness 1.00 [0.61, 1.00] (n=6); abstention recall 0.50 [0.09, 0.91] (n=2);
leak rate 0.00 [0.00, 0.66] (n=2). Too few questions to judge against the bar.

## Why the missed bars were missed

From the [failure analysis](2026-11-26-test-failures.md) and the run's stored answers.

- **Lookup (0.61) and narrative (0.21):** most failures are abstentions, not wrong answers. 53 of the 75 failed main-run
  questions stopped on the agent's 90 s time budget (lookup 27, narrative 6), which includes provider waits and
  retries (NVIDIA: 31 timeouts, 85 malformed replies in this run). Another 15 drafts (lookup 8, narrative 7) had no
  claim pass the verifier, so the agent declined. Accuracy when answered stays 0.99.
- **Abstention precision (0.34):** the same abstentions on answerable questions count against it (106 abstentions,
  36 of them on unanswerable questions).
- **Latency p95 (90.0 s):** p95 sits at the 90 s budget. Split (`split2.sh`, 350 questions without a cache hit): model
  time p50 36.7 s / p95 81.5 s, retry waits p95 0.4 s, own time p95 15.0 s. The answer model is a 550B model on a
  free endpoint, paced at 20 requests/min; its calls took p50 4.7 s / p95 18.6 s each (1,804 calls).
- **Citation precision (0.31) and hit@10 (0.10):** not investigated in this run. Both were also below the bar on dev
  (0.40 and 0.16).
- **Agent vs hybrid on every type:** narrative (n=8 on dev) has a CI that spans 0, and on unanswerable both pipelines
  were correct on all 14, so the difference is 0.

A missed bar is reported with its reason; it is not a reason to re-run the test split, and the test split was not
re-run.
