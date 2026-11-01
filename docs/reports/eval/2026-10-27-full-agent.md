# Eval report: agent · full

- Run `8139fc5f-40c7-41a9-a3a0-be8852ff6d8a` · started 2026-10-27T12:35:33.030107+00:00
- Config hash `08f9191680a6601eb49c934f8b9c67c6a0548e0c059d82df049b95f22a97d92d` · golden set `v1`
- Pinned models: judge: groq/openai/gpt-oss-20b, judge_secondary: ollama/qwen2.5:7b-instruct, reasoning: ollama/qwen2.5:7b-instruct

Values are point estimates with 95% intervals (Wilson for rates, bootstrap for means).

## Overall

| Metric | Value |
|---|---|
| correct | 0.42 [0.34, 0.50] (n=143) |
| numeric_accuracy | 0.32 [0.23, 0.42] (n=82) |
| citation_precision | 0.46 [0.34, 0.59] (n=59) |
| faithfulness | 0.95 [0.86, 0.98] (n=58) |
| abstention_precision | 0.29 [0.20, 0.39] (n=84) |
| abstention_recall | 0.89 [0.72, 0.96] (n=27) |
| leak_rate | 0.00 [0.00, 0.56] (n=3) |
| hit@5 | 0.25 [0.18, 0.34] (n=112) |
| hit@10 | 0.27 [0.19, 0.36] (n=112) |
| mrr | 0.16 [0.11, 0.23] (n=112) |

## By question type

| Type | correct | numeric_accuracy | citation_precision | faithfulness | abstention_precision | abstention_recall | leak_rate | hit@5 | hit@10 | mrr |
|---|---|---|---|---|---|---|---|---|---|---|
| calculation | 0.07 [0.02, 0.23] (n=28) | 0.07 [0.02, 0.23] (n=28) | 0.25 [0.00, 0.50] (n=8) | 0.90 [0.60, 0.98] (n=10) | 0.00 [0.00, 0.16] (n=20) | — | — | 0.15 [0.06, 0.32] (n=27) | 0.15 [0.06, 0.32] (n=27) | 0.12 [0.01, 0.26] (n=27) |
| comparison | 0.33 [0.18, 0.53] (n=24) | 0.33 [0.18, 0.53] (n=24) | 0.18 [0.00, 0.45] (n=11) | 1.00 [0.34, 1.00] (n=2) | 0.00 [0.00, 0.23] (n=13) | — | — | 0.22 [0.10, 0.42] (n=23) | 0.26 [0.13, 0.46] (n=23) | 0.12 [0.03, 0.23] (n=23) |
| lookup | 0.53 [0.36, 0.70] (n=30) | 0.53 [0.36, 0.70] (n=30) | 0.38 [0.19, 0.57] (n=21) | 1.00 [0.76, 1.00] (n=12) | 0.00 [0.00, 0.30] (n=9) | — | — | 0.20 [0.10, 0.37] (n=30) | 0.20 [0.10, 0.37] (n=30) | 0.10 [0.03, 0.19] (n=30) |
| narrative | 0.30 [0.16, 0.48] (n=27) | — | 0.92 [0.77, 1.00] (n=13) | 0.93 [0.77, 0.98] (n=27) | 0.00 [0.00, 0.22] (n=14) | — | — | 0.44 [0.27, 0.63] (n=25) | 0.48 [0.30, 0.67] (n=25) | 0.32 [0.17, 0.49] (n=25) |
| team_note | 0.40 [0.17, 0.69] (n=10) | — | 0.75 [0.25, 1.00] (n=4) | 1.00 [0.65, 1.00] (n=7) | 0.33 [0.10, 0.70] (n=6) | 0.67 [0.21, 0.94] (n=3) | 0.00 [0.00, 0.56] (n=3) | 0.29 [0.08, 0.64] (n=7) | 0.29 [0.08, 0.64] (n=7) | 0.21 [0.00, 0.50] (n=7) |
| unanswerable | 0.92 [0.74, 0.98] (n=24) | — | 0.00 [0.00, 0.00] (n=2) | — | 1.00 [0.85, 1.00] (n=22) | 0.92 [0.74, 0.98] (n=24) | — | — | — | — |

## Cost and latency

- Latency: p50 193 ms · p95 42661 ms
- Tokens: 1,342,415

## Judge calibration

- Judge vs exact numeric truth: agreement 0.96, Cohen's κ 0.90 (n=24)
- Primary vs secondary judge agreement: 0.83 on 6 sampled questions
- Judge disagreements: calculation-008

## Incorrect answers (first 10)

- `calculation-002`
- `calculation-003`
- `calculation-004`
- `calculation-005`
- `calculation-006`
- `calculation-007`
- `calculation-008`
- `calculation-009`
- `calculation-010`
- `calculation-011`
