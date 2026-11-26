# Eval report: agent · full

- Run `f735c0fd-ca89-48a0-831b-c43fc73386f3` · started 2026-11-24T19:30:05.722078+00:00
- Config hash `2e9b2d1a2a9580e4f954902aab4f83ec26281801f11065356b0134ba6f645854` · prompt `4cd9062d31fa` · golden set `v2`
- Pinned models: judge: groq/qwen/qwen3.8-27b, judge_secondary: groq/openai/gpt-oss-120b, reasoning: nvidia/nvidia/nemotron-3-ultra-550b-a55b

Values are point estimates with 95% intervals (Wilson for rates, bootstrap for means).

## Overall

| Metric | Value |
|---|---|
| correct | 0.92 [0.87, 0.96] (n=145) |
| coverage | 0.93 [0.87, 0.96] (n=131) |
| accuracy_when_answered | 0.98 [0.94, 1.00] (n=122) |
| key_point_coverage | 0.65 [0.40, 0.90] (n=4) |
| numeric_accuracy | 0.96 [0.91, 0.98] (n=123) |
| citation_precision | 0.40 [0.32, 0.48] (n=122) |
| faithfulness | 0.98 [0.89, 1.00] (n=49) |
| abstention_precision | 0.61 [0.41, 0.78] (n=23) |
| abstention_recall | 1.00 [0.78, 1.00] (n=14) |
| hit@5 | 0.13 [0.08, 0.21] (n=114) |
| hit@10 | 0.16 [0.10, 0.24] (n=114) |
| mrr | 0.08 [0.04, 0.12] (n=114) |
| evidence_recall@10 | 0.16 [0.10, 0.22] (n=114) |

## By question type

| Type | correct | coverage | accuracy_when_answered | key_point_coverage | numeric_accuracy | citation_precision | faithfulness | abstention_precision | abstention_recall | hit@5 | hit@10 | mrr | evidence_recall@10 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| calculation | 0.95 [0.83, 0.99] (n=38) | 0.95 [0.83, 0.99] (n=38) | 1.00 [0.90, 1.00] (n=36) | — | 0.95 [0.83, 0.99] (n=38) | 0.33 [0.19, 0.50] (n=36) | 0.93 [0.69, 0.99] (n=14) | 0.00 [0.00, 0.66] (n=2) | — | 0.03 [0.01, 0.15] (n=35) | 0.03 [0.01, 0.15] (n=35) | 0.01 [0.00, 0.04] (n=35) | 0.03 [0.00, 0.09] (n=35) |
| comparison | 0.97 [0.85, 0.99] (n=34) | 0.97 [0.85, 0.99] (n=34) | 1.00 [0.90, 1.00] (n=33) | — | 0.97 [0.85, 0.99] (n=34) | 0.30 [0.15, 0.48] (n=33) | 1.00 [0.72, 1.00] (n=10) | 0.00 [0.00, 0.79] (n=1) | — | 0.00 [0.00, 0.13] (n=25) | 0.00 [0.00, 0.13] (n=25) | 0.00 [0.00, 0.00] (n=25) | 0.00 [0.00, 0.00] (n=25) |
| lookup | 0.96 [0.87, 0.99] (n=51) | 0.96 [0.87, 0.99] (n=51) | 1.00 [0.93, 1.00] (n=49) | — | 0.96 [0.87, 0.99] (n=51) | 0.46 [0.33, 0.60] (n=49) | 1.00 [0.82, 1.00] (n=17) | 0.00 [0.00, 0.66] (n=2) | — | 0.21 [0.12, 0.35] (n=47) | 0.26 [0.15, 0.40] (n=47) | 0.11 [0.05, 0.18] (n=47) | 0.26 [0.13, 0.38] (n=47) |
| narrative | 0.25 [0.07, 0.59] (n=8) | 0.50 [0.22, 0.78] (n=8) | 0.50 [0.15, 0.85] (n=4) | 0.65 [0.40, 0.90] (n=4) | — | 1.00 [1.00, 1.00] (n=4) | 1.00 [0.68, 1.00] (n=8) | 0.00 [0.00, 0.49] (n=4) | — | 0.57 [0.25, 0.84] (n=7) | 0.71 [0.36, 0.92] (n=7) | 0.43 [0.16, 0.71] (n=7) | 0.71 [0.43, 1.00] (n=7) |
| unanswerable | 1.00 [0.78, 1.00] (n=14) | — | — | — | — | — | — | 1.00 [0.78, 1.00] (n=14) | 1.00 [0.78, 1.00] (n=14) | — | — | — | — |

## Cost and latency

- Latency: p50 0 ms · p95 0 ms (n=0 uncached questions)
- Cache hits: 145 of 145 questions (excluded from latency)
- Tokens: 1,539,016
- Cost at list prices: $0.0000 (145 priced questions; local models are $0)

## Judge calibration

- Judge vs exact numeric truth: agreement 1.00, Cohen's κ 1.00 (n=41)
- Primary vs secondary judge agreement: 1.00 on 11 sampled questions
- Judge vs human labels (narrative, team notes): pending (0 of 40 labelled)

## Trajectory

The path the agent took: whether its first tool fits the question type, tool calls beyond the fewest an answer needs, identical calls repeated, and model switches within a role (a fallback mid-run).

| Type | n | Right first tool | Steps over minimum (mean) | Repeated calls (mean) | Model switches | Tokens p50 | Latency p50 |
|---|---|---|---|---|---|---|---|
| calculation | 38 | 100% | 1.37 | 0.03 | 0 | 9362 | 0.1 s |
| comparison | 34 | 100% | 1.06 | 0.00 | 0 | 9108 | 0.1 s |
| lookup | 51 | 90% | 0.73 | 0.00 | 0 | 5618 | 0.1 s |
| narrative | 8 | 100% | 1.25 | 0.00 | 0 | 12900 | 39.7 s |
| unanswerable | 14 | — | 3.43 | 0.00 | 0 | 15587 | 12.2 s |

## Incorrect answers (first 10)

- `calculation-045`
- `calculation-071`
- `comparison-140`
- `lookup-082`
- `lookup-138`
- `narrative-003`
- `narrative-005`
- `narrative-011`
- `narrative-016`
- `narrative-020`

## Retrieval coverage of the grader

17 questions unscorable for retrieval (a company's gold evidence couldn't be located, so hit@k is not computed rather than scored on one side): `calculation-054`, `calculation-069`, `calculation-089`, `comparison-045`, `comparison-054`, `comparison-069`, `comparison-071`, `comparison-075`, `comparison-118`, `comparison-140`, `comparison-147`, `comparison-151`, `lookup-057`, `lookup-065`, `lookup-104`, `lookup-124`, `narrative-021`
