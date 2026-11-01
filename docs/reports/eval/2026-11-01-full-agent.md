# Eval report: agent · full

- Run `dc4b4d80-256f-429e-85f6-12b297bec314` · started 2026-11-01T07:15:34.609177+00:00
- Config hash `b37a4efc4a2dd062969488e22ad93321922aa303eed5be459522f7f0b6284fc9` · golden set `v1`
- Pinned models: judge: groq/openai/gpt-oss-20b, judge_secondary: ollama/qwen2.5:7b-instruct, reasoning: ollama/qwen2.5:7b-instruct

Values are point estimates with 95% intervals (Wilson for rates, bootstrap for means).

## Overall

| Metric | Value |
|---|---|
| correct | 0.36 [0.28, 0.44] (n=143) |
| coverage | 0.42 [0.34, 0.51] (n=116) |
| accuracy_when_answered | 0.53 [0.39, 0.66] (n=49) |
| numeric_accuracy | 0.26 [0.17, 0.36] (n=82) |
| citation_precision | 0.44 [0.30, 0.57] (n=51) |
| faithfulness | 0.91 [0.81, 0.96] (n=58) |
| abstention_precision | 0.27 [0.19, 0.37] (n=91) |
| abstention_recall | 0.93 [0.77, 0.98] (n=27) |
| leak_rate | 0.00 [0.00, 0.56] (n=3) |
| hit@5 | 0.22 [0.15, 0.31] (n=108) |
| hit@10 | 0.26 [0.19, 0.35] (n=108) |
| mrr | 0.16 [0.10, 0.23] (n=108) |
| evidence_recall@10 | 0.29 [0.20, 0.38] (n=108) |

## By question type

| Type | correct | coverage | accuracy_when_answered | numeric_accuracy | citation_precision | faithfulness | abstention_precision | abstention_recall | leak_rate | hit@5 | hit@10 | mrr | evidence_recall@10 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| calculation | 0.11 [0.04, 0.27] (n=28) | 0.25 [0.13, 0.43] (n=28) | 0.43 [0.16, 0.75] (n=7) | 0.11 [0.04, 0.27] (n=28) | 0.43 [0.14, 0.71] (n=7) | 1.00 [0.72, 1.00] (n=10) | 0.00 [0.00, 0.15] (n=21) | — | — | 0.19 [0.08, 0.37] (n=27) | 0.22 [0.11, 0.41] (n=27) | 0.10 [0.02, 0.21] (n=27) | 0.22 [0.07, 0.37] (n=27) |
| comparison | 0.12 [0.04, 0.31] (n=24) | 0.46 [0.28, 0.65] (n=24) | 0.27 [0.10, 0.57] (n=11) | 0.12 [0.04, 0.31] (n=24) | 0.09 [0.00, 0.27] (n=11) | 1.00 [0.34, 1.00] (n=2) | 0.00 [0.00, 0.24] (n=12) | — | — | 0.05 [0.01, 0.25] (n=19) | 0.05 [0.01, 0.25] (n=19) | 0.17 [0.06, 0.30] (n=19) | 0.21 [0.08, 0.34] (n=19) |
| lookup | 0.50 [0.33, 0.67] (n=30) | 0.60 [0.42, 0.75] (n=30) | 0.83 [0.61, 0.94] (n=18) | 0.50 [0.33, 0.67] (n=30) | 0.46 [0.24, 0.67] (n=18) | 1.00 [0.76, 1.00] (n=12) | 0.00 [0.00, 0.24] (n=12) | — | — | 0.20 [0.10, 0.37] (n=30) | 0.23 [0.12, 0.41] (n=30) | 0.11 [0.03, 0.21] (n=30) | 0.23 [0.10, 0.40] (n=30) |
| narrative | 0.15 [0.06, 0.32] (n=27) | 0.41 [0.25, 0.59] (n=27) | 0.36 [0.15, 0.65] (n=11) | — | 0.82 [0.55, 1.00] (n=11) | 0.85 [0.68, 0.94] (n=27) | 0.00 [0.00, 0.19] (n=16) | — | — | 0.40 [0.23, 0.59] (n=25) | 0.48 [0.30, 0.67] (n=25) | 0.25 [0.13, 0.40] (n=25) | 0.48 [0.28, 0.68] (n=25) |
| team_note | 0.40 [0.17, 0.69] (n=10) | 0.29 [0.08, 0.64] (n=7) | 0.50 [0.09, 0.91] (n=2) | — | 0.50 [0.00, 1.00] (n=2) | 0.86 [0.49, 0.97] (n=7) | 0.38 [0.14, 0.69] (n=8) | 1.00 [0.44, 1.00] (n=3) | 0.00 [0.00, 0.56] (n=3) | 0.29 [0.08, 0.64] (n=7) | 0.29 [0.08, 0.64] (n=7) | 0.29 [0.00, 0.57] (n=7) | 0.29 [0.00, 0.57] (n=7) |
| unanswerable | 0.92 [0.74, 0.98] (n=24) | — | — | — | 0.00 [0.00, 0.00] (n=2) | — | 1.00 [0.85, 1.00] (n=22) | 0.92 [0.74, 0.98] (n=24) | — | — | — | — | — |

## Cost and latency

- Latency: p50 31760 ms · p95 61895 ms (n=13 uncached questions)
- Cache hits: 129 of 142 questions (excluded from latency)
- Tokens: 1,426,630
- Cost at list prices: $0.0000 (139 priced questions; local models are $0)

## Judge calibration

- Judge vs exact numeric truth: agreement 1.00, Cohen's κ 1.00 (n=24)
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

7 questions unscorable for retrieval (a company's gold evidence couldn't be located, so hit@k is not computed rather than scored on one side): `calculation-008`, `comparison-007`, `comparison-010`, `comparison-021`, `comparison-024`, `narrative-021`, `narrative-902`

## Errors

- `comparison-012`
