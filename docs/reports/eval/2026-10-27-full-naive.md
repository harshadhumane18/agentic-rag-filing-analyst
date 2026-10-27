# Eval report: naive · full

- Run `3747bff0-110b-44d3-b31c-38c349bb07b4` · started 2026-10-27T10:35:13.498136+00:00
- Config hash `130d93a087b03982cd53a8f7552d24b674b5f1dcbd9d9c0dc919f732be8be5a7` · golden set `v1`
- Pinned models: judge: groq/openai/gpt-oss-20b, judge_secondary: ollama/qwen2.5:7b-instruct, reasoning: ollama/qwen2.5:7b-instruct

Values are point estimates with 95% intervals (Wilson for rates, bootstrap for means).

## Overall

| Metric | Value |
|---|---|
| correct | 0.27 [0.21, 0.35] (n=143) |
| numeric_accuracy | 0.02 [0.01, 0.08] (n=82) |
| citation_precision | 0.44 [0.31, 0.57] (n=58) |
| faithfulness | 0.72 [0.60, 0.82] (n=58) |
| abstention_precision | 0.29 [0.21, 0.40] (n=85) |
| abstention_recall | 0.93 [0.77, 0.98] (n=27) |
| leak_rate | 0.00 [0.00, 0.56] (n=3) |
| hit@5 | 0.09 [0.05, 0.16] (n=112) |
| hit@10 | 0.11 [0.06, 0.18] (n=112) |
| mrr | 0.07 [0.03, 0.11] (n=112) |

## By question type

| Type | correct | numeric_accuracy | citation_precision | faithfulness | abstention_precision | abstention_recall | leak_rate | hit@5 | hit@10 | mrr |
|---|---|---|---|---|---|---|---|---|---|---|
| calculation | 0.00 [0.00, 0.12] (n=28) | 0.00 [0.00, 0.12] (n=28) | 0.25 [0.00, 0.62] (n=8) | 0.80 [0.49, 0.94] (n=10) | 0.00 [0.00, 0.16] (n=20) | — | — | 0.00 [0.00, 0.12] (n=27) | 0.00 [0.00, 0.12] (n=27) | 0.00 [0.00, 0.00] (n=27) |
| comparison | 0.00 [0.00, 0.14] (n=24) | 0.00 [0.00, 0.14] (n=24) | 0.00 [0.00, 0.00] (n=8) | 1.00 [0.34, 1.00] (n=2) | 0.00 [0.00, 0.19] (n=16) | — | — | 0.00 [0.00, 0.14] (n=23) | 0.00 [0.00, 0.14] (n=23) | 0.00 [0.00, 0.00] (n=23) |
| lookup | 0.07 [0.02, 0.21] (n=30) | 0.07 [0.02, 0.21] (n=30) | 0.47 [0.20, 0.73] (n=15) | 0.83 [0.55, 0.95] (n=12) | 0.00 [0.00, 0.20] (n=15) | — | — | 0.03 [0.01, 0.17] (n=30) | 0.07 [0.02, 0.21] (n=30) | 0.02 [0.00, 0.04] (n=30) |
| narrative | 0.41 [0.25, 0.59] (n=27) | — | 0.66 [0.46, 0.85] (n=20) | 0.67 [0.48, 0.81] (n=27) | 0.00 [0.00, 0.35] (n=7) | — | — | 0.24 [0.11, 0.43] (n=25) | 0.28 [0.14, 0.48] (n=25) | 0.20 [0.07, 0.35] (n=25) |
| team_note | 0.30 [0.11, 0.60] (n=10) | — | 0.56 [0.17, 0.89] (n=6) | 0.57 [0.25, 0.84] (n=7) | 0.50 [0.15, 0.85] (n=4) | 0.67 [0.21, 0.94] (n=3) | 0.00 [0.00, 0.56] (n=3) | 0.43 [0.16, 0.75] (n=7) | 0.43 [0.16, 0.75] (n=7) | 0.31 [0.03, 0.63] (n=7) |
| unanswerable | 0.96 [0.80, 0.99] (n=24) | — | 0.00 [0.00, 0.00] (n=1) | — | 1.00 [0.86, 1.00] (n=23) | 0.96 [0.80, 0.99] (n=24) | — | — | — | — |

## Cost and latency

- Latency: p50 7499 ms · p95 14108 ms
- Tokens: 373,861

## Judge calibration

- Judge vs exact numeric truth: agreement 0.92, Cohen's κ 0.47 (n=24)
- Primary vs secondary judge agreement: 1.00 on 6 sampled questions

## Incorrect answers (first 10)

- `calculation-001`
- `calculation-002`
- `calculation-003`
- `calculation-004`
- `calculation-005`
- `calculation-006`
- `calculation-007`
- `calculation-008`
- `calculation-009`
- `calculation-010`
