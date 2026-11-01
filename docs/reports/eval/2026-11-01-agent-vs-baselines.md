# Agent vs baselines (full tier, M9 grader)

The same 143 golden questions, answer model and judges for all three runs:
- **Answers:** `qwen2.5:7b-instruct` on the local GPU.
- **Judge:** `gpt-oss-20b` (Groq), with code grading numbers and abstentions.

Values are point estimates with 95% intervals. Full reports: [agent](2026-11-01-full-agent.md), [hybrid](2026-11-01-full-hybrid.md), [naive](2026-11-01-full-naive.md). What changed since the 2026-10-27 tables, and why: [CHANGELOG](CHANGELOG.md).

| Metric | Naive | Hybrid (M3) | **Agent (M4)** |
|---|---|---|---|
| **Correct** (n=143) | 0.24 [0.18, 0.32] | 0.30 [0.23, 0.38] | **0.36 [0.28, 0.44]** |
| **Numeric accuracy** (n=82) | 0.01 [0.00, 0.07] | 0.10 [0.05, 0.18] | **0.26 [0.17, 0.36]** |
| **Faithfulness** (judged, n=58) | 0.62 [0.49, 0.73] | 0.72 [0.60, 0.82] | **0.91 [0.81, 0.96]** |
| Coverage (answered, of answerable; n=116) | 0.43 | 0.53 | 0.42 |
| Accuracy when answered | 0.24 (n=50) | 0.39 (n=62) | **0.53** (n=49) |
| Citation precision | 0.35 | 0.48 | 0.44 |
| Abstention recall (n=27) | 0.85 | 0.70 | **0.93** |
| Cross-team leak rate | 0.00 | 0.00 | 0.00 |
| Run errors | 0 | 0 | 1 (counted wrong) |

**Correct, by type:**

| Type | Naive | Hybrid | Agent |
|---|---|---|---|
| Lookup (n=30) | 0.03 | 0.27 | **0.50** |
| Calculation (n=28) | 0.00 | 0.00 | **0.11** |
| Comparison (n=24) | 0.00 | 0.00 | **0.12** |
| Narrative (n=27) | 0.33 | **0.48** | 0.15 |
| Team note (n=10) | 0.40 | **0.50** | 0.40 |
| Unanswerable (n=24) | 0.88 | 0.71 | **0.92** |

**Reading:**
- **The agent's advantage is on numbers.** It's the only pipeline that gets calculations and comparisons right under the M9 grader, which requires the final value and, for comparisons, the right leader. The baselines answer from passages and can't produce a computed value.
- **The agent answers less often than hybrid, but is right more often when it does** (0.53 vs 0.39). That's the verifier at work: unsupported drafts are removed, and the agent abstains instead.
- **Narrative questions are the agent's weak spot** (0.15 vs hybrid 0.48). Of its 23 narrative failures:
  - 7: the model declined despite some evidence
  - 7: the judge rated the answer incomplete
  - 6: every drafted claim failed verification
  - 3: no evidence was found

  This is the clearest target for the gpt-oss-120b run and for M13 retrieval work.
- **Faithfulness:** the agent's answers contain unsupported content far less often (0.91 vs 0.62 and 0.72). The interval is clearly separated from naive's and barely touches hybrid's (agent's lower bound 0.81 vs hybrid's upper bound 0.82).
