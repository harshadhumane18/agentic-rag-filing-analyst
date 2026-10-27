# Agent vs baselines (full tier)

Same 143 golden questions, answer model and judges for all runs:
- **Answers:** `qwen2.5:7b-instruct` on the local GPU.
- **Judge:** `gpt-oss-20b`, with code grading numbers and abstentions.

Values are point estimates with 95% intervals. Full report for the agent: [2026-10-27-full-agent.md](2026-10-27-full-agent.md).

| Metric | Naive | Hybrid (M3) | **Agent (M4)** |
|---|---|---|---|
| **Correct** (n=143) | 0.27 [0.21, 0.35] | 0.34 [0.26, 0.42] | **0.42 [0.34, 0.50]** |
| **Numeric accuracy** (n=82) | 0.02 [0.01, 0.08] | 0.09 [0.04, 0.17] | **0.32 [0.23, 0.42]** |
| **Faithfulness** (judged) | 0.72 [0.60, 0.82] | 0.57 [0.44, 0.69] | **0.95 [0.86, 0.98]** |
| Citation precision | 0.44 | 0.44 | 0.46 |
| Abstention recall (n=27) | 0.93 | 0.96 | 0.89 |
| Cross-team leak rate | 0.00 | 0.00 | 0.00 |

**Correct, by type:**

| Type | Naive | Hybrid | Agent |
|---|---|---|---|
| lookup (n=30) | 0.07 | 0.23 | **0.53** |
| comparison (n=24) | 0.00 | 0.00 | **0.33** |
| calculation (n=28) | 0.00 | 0.00 | 0.07 |
| narrative (n=27) | 0.41 | 0.48 | 0.30 |
| team note (n=10) | 0.30 | 0.40 | 0.40 |
| unanswerable (n=24) | 0.96 | 1.00 | 0.92 |

**Cost:**
- 9.4K tokens per question on average, against the ~8–10K budget.
- Latency (first agent run; the second reused cached LLM responses): p50 22 s, p95 53 s on a laptop GPU.

**Judge calibration:** agreement with exact numeric truth 0.96 (Cohen's κ 0.90, n=24).

## What the numbers say
- **Numbers became trustworthy.** Numeric accuracy is up 3.5× over hybrid and 16× over naive, with intervals that don't overlap. That comes from exact XBRL lookups and the sandboxed calculator.
- **What is shown is supported.** Faithfulness is 0.95 vs 0.57 for hybrid, because verification removes unsupported claims before display.
- **Comparisons now work** (0 → 0.33): the agent looks up each company separately.
- **Weak spots, with a 7B answer model:**
  - **Calculations (0.07):** the model often fails to chain fetch → `calculate`. In traces with the right pattern, results are exact (AMZN FY2023 operating margin 6.41%, AAPL FY24 revenue growth 2.02%).
  - **Narrative (0.30) trails hybrid (0.48).** Strict verification turns weakly supported prose into abstentions (37 "insufficient verified evidence" outcomes). The system errs toward abstaining over being confidently wrong; the trade-off is measured, not hidden.
- **These are 7B-model numbers.** The production route (`gpt-oss-120b`) wasn't available on the free tier that day. Re-running with `--pin reasoning=groq/openai/gpt-oss-120b` is the next measurement.

## How the first agent run was debugged
The first full run (`a7148ab2`) scored 0.35 correct and 0.15 on narrative. Two root causes were found from the data, not guessed:
1. **26 false "not in corpus" abstentions.** Company names as written ("Microsoft Corp.") didn't match stored names, and without an SEC lookup an unmatched name meant "unknown". Fixed: names are normalised, and an unmatched name is "unverified" (the agent proceeds).
2. **Textual claims checked against whole passages diluted the NLI model:** 0.003–0.14 vs 0.95–0.98 on the supporting 2-sentence window. Fixed: claims are checked against sentence windows.

Before that run, traces had also exposed a provenance hole: the 7B model typed figures straight into `calculate`. The fix now refuses typed-in figures (ADR-0010).

**Runs:** naive `3747bff0`, hybrid `b9ab32f4`, agent v1 `a7148ab2`, **agent v2 `8139fc5f`**.
