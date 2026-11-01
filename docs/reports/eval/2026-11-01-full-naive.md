# Eval report: naive · full

- Run `ec77a48d-5dfa-4d0b-bd72-146b1ba563b6` · started 2026-11-01T06:23:19.898928+00:00
- Config hash `762959ead8539ae2d61542ad04fe6cf88902b90fd524b9ebd1722dc7f6e8a52d` · golden set `v1`
- Pinned models: judge: groq/openai/gpt-oss-20b, judge_secondary: ollama/qwen2.5:7b-instruct, reasoning: ollama/qwen2.5:7b-instruct

Values are point estimates with 95% intervals (Wilson for rates, bootstrap for means).

## Overall

| Metric | Value |
|---|---|
| correct | 0.24 [0.18, 0.32] (n=143) |
| coverage | 0.43 [0.34, 0.52] (n=116) |
| accuracy_when_answered | 0.24 [0.14, 0.37] (n=50) |
| numeric_accuracy | 0.01 [0.00, 0.07] (n=82) |
| citation_precision | 0.35 [0.23, 0.48] (n=53) |
| faithfulness | 0.62 [0.49, 0.73] (n=58) |
| abstention_precision | 0.26 [0.18, 0.36] (n=89) |
| abstention_recall | 0.85 [0.68, 0.94] (n=27) |
| leak_rate | 0.00 [0.00, 0.56] (n=3) |
| hit@5 | 0.09 [0.05, 0.16] (n=108) |
| hit@10 | 0.11 [0.06, 0.18] (n=108) |
| mrr | 0.07 [0.03, 0.12] (n=108) |
| evidence_recall@10 | 0.11 [0.06, 0.18] (n=108) |

## By question type

| Type | correct | coverage | accuracy_when_answered | numeric_accuracy | citation_precision | faithfulness | abstention_precision | abstention_recall | leak_rate | hit@5 | hit@10 | mrr | evidence_recall@10 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| calculation | 0.00 [0.00, 0.12] (n=28) | 0.25 [0.13, 0.43] (n=28) | 0.00 [0.00, 0.35] (n=7) | 0.00 [0.00, 0.12] (n=28) | 0.29 [0.00, 0.57] (n=7) | 0.90 [0.60, 0.98] (n=10) | 0.00 [0.00, 0.15] (n=21) | — | — | 0.00 [0.00, 0.12] (n=27) | 0.00 [0.00, 0.12] (n=27) | 0.00 [0.00, 0.00] (n=27) | 0.00 [0.00, 0.00] (n=27) |
| comparison | 0.00 [0.00, 0.14] (n=24) | 0.12 [0.04, 0.31] (n=24) | 0.00 [0.00, 0.56] (n=3) | 0.00 [0.00, 0.14] (n=24) | 0.00 [0.00, 0.00] (n=3) | 0.50 [0.09, 0.91] (n=2) | 0.00 [0.00, 0.15] (n=21) | — | — | 0.00 [0.00, 0.17] (n=19) | 0.00 [0.00, 0.17] (n=19) | 0.00 [0.00, 0.00] (n=19) | 0.00 [0.00, 0.00] (n=19) |
| lookup | 0.03 [0.01, 0.17] (n=30) | 0.50 [0.33, 0.67] (n=30) | 0.07 [0.01, 0.30] (n=15) | 0.03 [0.01, 0.17] (n=30) | 0.25 [0.04, 0.50] (n=14) | 0.67 [0.39, 0.86] (n=12) | 0.00 [0.00, 0.20] (n=15) | — | — | 0.03 [0.01, 0.17] (n=30) | 0.07 [0.02, 0.21] (n=30) | 0.01 [0.00, 0.03] (n=30) | 0.07 [0.00, 0.17] (n=30) |
| narrative | 0.33 [0.19, 0.52] (n=27) | 0.74 [0.55, 0.87] (n=27) | 0.45 [0.26, 0.66] (n=20) | — | 0.50 [0.30, 0.70] (n=20) | 0.56 [0.37, 0.72] (n=27) | 0.00 [0.00, 0.35] (n=7) | — | — | 0.24 [0.11, 0.43] (n=25) | 0.28 [0.14, 0.48] (n=25) | 0.20 [0.07, 0.35] (n=25) | 0.28 [0.12, 0.48] (n=25) |
| team_note | 0.40 [0.17, 0.69] (n=10) | 0.71 [0.36, 0.92] (n=7) | 0.40 [0.12, 0.77] (n=5) | — | 0.54 [0.17, 0.88] (n=6) | 0.43 [0.16, 0.75] (n=7) | 0.50 [0.15, 0.85] (n=4) | 0.67 [0.21, 0.94] (n=3) | 0.00 [0.00, 0.56] (n=3) | 0.43 [0.16, 0.75] (n=7) | 0.43 [0.16, 0.75] (n=7) | 0.31 [0.03, 0.63] (n=7) | 0.43 [0.14, 0.86] (n=7) |
| unanswerable | 0.88 [0.69, 0.96] (n=24) | — | — | — | 0.00 [0.00, 0.00] (n=3) | — | 1.00 [0.85, 1.00] (n=21) | 0.88 [0.69, 0.96] (n=24) | — | — | — | — | — |

## Cost and latency

- Latency: p50 7878 ms · p95 17526 ms (n=143 uncached questions)
- Cache hits: 0 of 143 questions (excluded from latency)
- Tokens: 390,296
- Cost at list prices: $0.0000 (143 priced questions; local models are $0)

## Judge calibration

- Judge vs exact numeric truth: agreement 1.00, Cohen's κ 1.00 (n=24)
- Primary vs secondary judge agreement: 0.83 on 6 sampled questions
- Judge disagreements: lookup-008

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
