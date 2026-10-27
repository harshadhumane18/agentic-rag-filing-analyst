# Eval report: hybrid · full

- Run `b9ab32f4-f369-440d-9396-ddc6758d713b` · started 2026-10-27T10:48:52.852505+00:00
- Config hash `950f361dfa638cdf8281dbd5556e833503919797b90c1cadd7f427f363f3cc75` · golden set `v1`
- Pinned models: judge: groq/openai/gpt-oss-20b, judge_secondary: ollama/qwen2.5:7b-instruct, reasoning: ollama/qwen2.5:7b-instruct

Values are point estimates with 95% intervals (Wilson for rates, bootstrap for means).

## Overall

| Metric | Value |
|---|---|
| correct | 0.34 [0.26, 0.42] (n=143) |
| numeric_accuracy | 0.09 [0.04, 0.17] (n=82) |
| citation_precision | 0.44 [0.34, 0.55] (n=80) |
| faithfulness | 0.57 [0.44, 0.69] (n=58) |
| abstention_precision | 0.42 [0.30, 0.54] (n=62) |
| abstention_recall | 0.96 [0.82, 0.99] (n=27) |
| leak_rate | 0.00 [0.00, 0.56] (n=3) |
| hit@5 | 0.19 [0.13, 0.27] (n=112) |
| hit@10 | 0.26 [0.19, 0.35] (n=112) |
| mrr | 0.13 [0.08, 0.18] (n=112) |

## By question type

| Type | correct | numeric_accuracy | citation_precision | faithfulness | abstention_precision | abstention_recall | leak_rate | hit@5 | hit@10 | mrr |
|---|---|---|---|---|---|---|---|---|---|---|
| calculation | 0.00 [0.00, 0.12] (n=28) | 0.00 [0.00, 0.12] (n=28) | 0.22 [0.06, 0.44] (n=18) | 0.40 [0.17, 0.69] (n=10) | 0.00 [0.00, 0.28] (n=10) | — | — | 0.00 [0.00, 0.12] (n=27) | 0.11 [0.04, 0.28] (n=27) | 0.02 [0.00, 0.04] (n=27) |
| comparison | 0.00 [0.00, 0.14] (n=24) | 0.00 [0.00, 0.14] (n=24) | 0.00 [0.00, 0.00] (n=11) | 0.50 [0.09, 0.91] (n=2) | 0.00 [0.00, 0.23] (n=13) | — | — | 0.00 [0.00, 0.14] (n=23) | 0.04 [0.01, 0.21] (n=23) | 0.01 [0.00, 0.02] (n=23) |
| lookup | 0.23 [0.12, 0.41] (n=30) | 0.23 [0.12, 0.41] (n=30) | 0.43 [0.24, 0.62] (n=21) | 0.58 [0.32, 0.81] (n=12) | 0.00 [0.00, 0.30] (n=9) | — | — | 0.23 [0.12, 0.41] (n=30) | 0.33 [0.19, 0.51] (n=30) | 0.09 [0.04, 0.14] (n=30) |
| narrative | 0.48 [0.31, 0.66] (n=27) | — | 0.75 [0.57, 0.91] (n=22) | 0.67 [0.48, 0.81] (n=27) | 0.00 [0.00, 0.49] (n=4) | — | — | 0.40 [0.23, 0.59] (n=25) | 0.44 [0.27, 0.63] (n=25) | 0.30 [0.15, 0.48] (n=25) |
| team_note | 0.40 [0.17, 0.69] (n=10) | — | 0.75 [0.38, 1.00] (n=8) | 0.43 [0.16, 0.75] (n=7) | 1.00 [0.34, 1.00] (n=2) | 0.67 [0.21, 0.94] (n=3) | 0.00 [0.00, 0.56] (n=3) | 0.57 [0.25, 0.84] (n=7) | 0.57 [0.25, 0.84] (n=7) | 0.46 [0.14, 0.86] (n=7) |
| unanswerable | 1.00 [0.86, 1.00] (n=24) | — | — | — | 1.00 [0.86, 1.00] (n=24) | 1.00 [0.86, 1.00] (n=24) | — | — | — | — |

## Cost and latency

- Latency: p50 8020 ms · p95 17598 ms
- Tokens: 378,937

## Judge calibration

- Judge vs exact numeric truth: agreement 0.96, Cohen's κ 0.83 (n=24)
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
