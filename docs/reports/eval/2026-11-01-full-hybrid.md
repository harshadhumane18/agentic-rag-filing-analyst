# Eval report: hybrid · full

- Run `6a9dd223-f02f-430c-9a8d-060ba784a8c0` · started 2026-11-01T06:47:54.641081+00:00
- Config hash `dd6231a7223508a170b1bffc3d2ce7a5596056aa4c294c54edf702e2c9aec640` · golden set `v1`
- Pinned models: judge: groq/openai/gpt-oss-20b, judge_secondary: ollama/qwen2.5:7b-instruct, reasoning: ollama/qwen2.5:7b-instruct

Values are point estimates with 95% intervals (Wilson for rates, bootstrap for means).

## Overall

| Metric | Value |
|---|---|
| correct | 0.30 [0.23, 0.38] (n=143) |
| coverage | 0.53 [0.44, 0.62] (n=116) |
| accuracy_when_answered | 0.39 [0.28, 0.51] (n=62) |
| numeric_accuracy | 0.10 [0.05, 0.18] (n=82) |
| citation_precision | 0.48 [0.37, 0.60] (n=64) |
| faithfulness | 0.72 [0.60, 0.82] (n=58) |
| abstention_precision | 0.26 [0.17, 0.37] (n=73) |
| abstention_recall | 0.70 [0.52, 0.84] (n=27) |
| leak_rate | 0.00 [0.00, 0.56] (n=3) |
| hit@5 | 0.19 [0.13, 0.28] (n=108) |
| hit@10 | 0.26 [0.19, 0.35] (n=108) |
| mrr | 0.13 [0.08, 0.19] (n=108) |
| evidence_recall@10 | 0.26 [0.18, 0.34] (n=108) |

## By question type

| Type | correct | coverage | accuracy_when_answered | numeric_accuracy | citation_precision | faithfulness | abstention_precision | abstention_recall | leak_rate | hit@5 | hit@10 | mrr | evidence_recall@10 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| calculation | 0.00 [0.00, 0.12] (n=28) | 0.39 [0.24, 0.58] (n=28) | 0.00 [0.00, 0.26] (n=11) | 0.00 [0.00, 0.12] (n=28) | 0.27 [0.00, 0.55] (n=11) | 0.70 [0.40, 0.89] (n=10) | 0.00 [0.00, 0.18] (n=17) | — | — | 0.00 [0.00, 0.12] (n=27) | 0.11 [0.04, 0.28] (n=27) | 0.02 [0.00, 0.04] (n=27) | 0.11 [0.00, 0.22] (n=27) |
| comparison | 0.00 [0.00, 0.14] (n=24) | 0.17 [0.07, 0.36] (n=24) | 0.00 [0.00, 0.49] (n=4) | 0.00 [0.00, 0.14] (n=24) | 0.00 [0.00, 0.00] (n=4) | 1.00 [0.34, 1.00] (n=2) | 0.00 [0.00, 0.16] (n=20) | — | — | 0.00 [0.00, 0.17] (n=19) | 0.00 [0.00, 0.17] (n=19) | 0.00 [0.00, 0.00] (n=19) | 0.00 [0.00, 0.00] (n=19) |
| lookup | 0.27 [0.14, 0.44] (n=30) | 0.60 [0.42, 0.75] (n=30) | 0.44 [0.25, 0.66] (n=18) | 0.27 [0.14, 0.44] (n=30) | 0.47 [0.25, 0.69] (n=18) | 1.00 [0.76, 1.00] (n=12) | 0.00 [0.00, 0.24] (n=12) | — | — | 0.23 [0.12, 0.41] (n=30) | 0.33 [0.19, 0.51] (n=30) | 0.09 [0.04, 0.14] (n=30) | 0.33 [0.17, 0.50] (n=30) |
| narrative | 0.48 [0.31, 0.66] (n=27) | 0.81 [0.63, 0.92] (n=27) | 0.59 [0.39, 0.77] (n=22) | — | 0.68 [0.50, 0.86] (n=21) | 0.67 [0.48, 0.81] (n=27) | 0.00 [0.00, 0.43] (n=5) | — | — | 0.40 [0.23, 0.59] (n=25) | 0.44 [0.27, 0.63] (n=25) | 0.30 [0.15, 0.48] (n=25) | 0.44 [0.24, 0.64] (n=25) |
| team_note | 0.50 [0.24, 0.76] (n=10) | 1.00 [0.65, 1.00] (n=7) | 0.43 [0.16, 0.75] (n=7) | — | 0.66 [0.31, 1.00] (n=8) | 0.43 [0.16, 0.75] (n=7) | 1.00 [0.34, 1.00] (n=2) | 0.67 [0.21, 0.94] (n=3) | 0.00 [0.00, 0.56] (n=3) | 0.57 [0.25, 0.84] (n=7) | 0.57 [0.25, 0.84] (n=7) | 0.46 [0.14, 0.86] (n=7) | 0.57 [0.14, 0.86] (n=7) |
| unanswerable | 0.71 [0.51, 0.85] (n=24) | — | — | — | 0.00 [0.00, 0.00] (n=2) | — | 1.00 [0.82, 1.00] (n=17) | 0.71 [0.51, 0.85] (n=24) | — | — | — | — | — |

## Cost and latency

- Latency: p50 8077 ms · p95 24045 ms (n=136 uncached questions)
- Cache hits: 7 of 143 questions (excluded from latency)
- Tokens: 408,111
- Cost at list prices: $0.0000 (143 priced questions; local models are $0)

## Judge calibration

- Judge vs exact numeric truth: agreement 0.92, Cohen's κ 0.75 (n=24)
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

## Retrieval coverage of the grader

8 questions unscorable for retrieval (a company's gold evidence couldn't be located, so hit@k is not computed rather than scored on one side): `calculation-008`, `comparison-007`, `comparison-010`, `comparison-012`, `comparison-021`, `comparison-024`, `narrative-021`, `narrative-902`
