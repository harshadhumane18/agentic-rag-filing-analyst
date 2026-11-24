# Eval report: hybrid · full

- Run `a741a10a-c27e-425e-add1-6e36d2e5d4a0` · started 2026-11-24T05:31:34.910026+00:00
- Config hash `b80fca09a16aa9f2eee4f9dbad3adc1d05fad9a205b81c3a12324b484a9a0e7c` · prompt `e033308f4e60` · golden set `v2`
- Pinned models: judge: groq/qwen/qwen3.8-27b, judge_secondary: groq/openai/gpt-oss-120b, reasoning: nvidia/nvidia/nemotron-3-ultra-550b-a55b

Values are point estimates with 95% intervals (Wilson for rates, bootstrap for means).

## Overall

| Metric | Value |
|---|---|
| correct | 0.26 [0.20, 0.34] (n=145) |
| coverage | 0.29 [0.22, 0.37] (n=131) |
| accuracy_when_answered | 0.63 [0.47, 0.77] (n=38) |
| key_point_coverage | 0.63 [0.40, 0.90] (n=4) |
| numeric_accuracy | 0.17 [0.11, 0.25] (n=123) |
| citation_precision | 0.63 [0.49, 0.77] (n=38) |
| faithfulness | 1.00 [0.92, 1.00] (n=47) |
| abstention_precision | 0.13 [0.08, 0.21] (n=105) |
| abstention_recall | 1.00 [0.78, 1.00] (n=14) |
| hit@5 | 0.10 [0.06, 0.17] (n=112) |
| hit@10 | 0.20 [0.13, 0.28] (n=112) |
| mrr | 0.07 [0.04, 0.11] (n=112) |
| evidence_recall@10 | 0.21 [0.13, 0.28] (n=112) |

## By question type

| Type | correct | coverage | accuracy_when_answered | key_point_coverage | numeric_accuracy | citation_precision | faithfulness | abstention_precision | abstention_recall | hit@5 | hit@10 | mrr | evidence_recall@10 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| calculation | 0.18 [0.09, 0.33] (n=38) | 0.32 [0.19, 0.47] (n=38) | 0.58 [0.32, 0.81] (n=12) | — | 0.18 [0.09, 0.33] (n=38) | 0.56 [0.31, 0.83] (n=12) | 1.00 [0.77, 1.00] (n=13) | 0.00 [0.00, 0.13] (n=25) | — | 0.12 [0.05, 0.27] (n=34) | 0.24 [0.12, 0.40] (n=34) | 0.06 [0.02, 0.11] (n=34) | 0.24 [0.09, 0.38] (n=34) |
| comparison | 0.00 [0.00, 0.10] (n=34) | 0.00 [0.00, 0.10] (n=34) | — | — | 0.00 [0.00, 0.10] (n=34) | — | 1.00 [0.72, 1.00] (n=10) | 0.00 [0.00, 0.10] (n=34) | — | 0.00 [0.00, 0.13] (n=25) | 0.00 [0.00, 0.13] (n=25) | 0.01 [0.00, 0.03] (n=25) | 0.04 [0.00, 0.10] (n=25) |
| lookup | 0.27 [0.17, 0.41] (n=51) | 0.43 [0.31, 0.57] (n=51) | 0.64 [0.43, 0.80] (n=22) | — | 0.27 [0.17, 0.41] (n=51) | 0.60 [0.41, 0.78] (n=22) | 1.00 [0.81, 1.00] (n=16) | 0.00 [0.00, 0.12] (n=28) | — | 0.11 [0.05, 0.23] (n=46) | 0.26 [0.16, 0.40] (n=46) | 0.08 [0.03, 0.16] (n=46) | 0.26 [0.13, 0.39] (n=46) |
| narrative | 0.38 [0.14, 0.69] (n=8) | 0.50 [0.22, 0.78] (n=8) | 0.75 [0.30, 0.95] (n=4) | 0.63 [0.40, 0.90] (n=4) | — | 1.00 [1.00, 1.00] (n=4) | 1.00 [0.68, 1.00] (n=8) | 0.00 [0.00, 0.49] (n=4) | — | 0.29 [0.08, 0.64] (n=7) | 0.29 [0.08, 0.64] (n=7) | 0.19 [0.00, 0.48] (n=7) | 0.29 [0.00, 0.57] (n=7) |
| unanswerable | 1.00 [0.78, 1.00] (n=14) | — | — | — | — | — | — | 1.00 [0.78, 1.00] (n=14) | 1.00 [0.78, 1.00] (n=14) | — | — | — | — |

## Cost and latency

- Latency: p50 8551 ms · p95 43727 ms (n=142 uncached questions)
- Cache hits: 1 of 143 questions (excluded from latency)
- Tokens: 466,413
- Cost at list prices: $0.0000 (143 priced questions; local models are $0)

## Judge calibration

- Judge vs exact numeric truth: agreement 0.97, Cohen's κ 0.92 (n=39)
- Primary vs secondary judge agreement: 1.00 on 10 sampled questions
- Judge vs human labels (narrative, team notes): pending (0 of 40 labelled)

## Incorrect answers (first 10)

- `calculation-002`
- `calculation-003`
- `calculation-010`
- `calculation-017`
- `calculation-023`
- `calculation-026`
- `calculation-028`
- `calculation-036`
- `calculation-045`
- `calculation-046`

## Retrieval coverage of the grader

17 questions unscorable for retrieval (a company's gold evidence couldn't be located, so hit@k is not computed rather than scored on one side): `calculation-054`, `calculation-069`, `calculation-089`, `comparison-045`, `comparison-054`, `comparison-069`, `comparison-071`, `comparison-075`, `comparison-118`, `comparison-140`, `comparison-147`, `comparison-151`, `lookup-057`, `lookup-065`, `lookup-104`, `lookup-124`, `narrative-021`

## Errors

- `calculation-072`
- `lookup-064`
