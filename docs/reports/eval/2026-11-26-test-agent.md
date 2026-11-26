# Eval report: agent · full

- Run `137443fa-8a24-42a4-b090-4dae5a2a78f1` · started 2026-11-25T19:46:12.488087+00:00
- Config hash `7cd2a2488b862baa4467c927f09af9326053a736c2c72eea4e33d186f41e0bb5` · prompt `4cd9062d31fa` · golden set `v2`
- Pinned models: judge: groq/qwen/qwen3.8-27b, judge_secondary: groq/openai/gpt-oss-120b, reasoning: nvidia/nvidia/nemotron-3-ultra-550b-a55b

Values are point estimates with 95% intervals (Wilson for rates, bootstrap for means).

## Overall

| Metric | Value |
|---|---|
| correct | 0.81 [0.76, 0.84] (n=388) |
| coverage | 0.80 [0.75, 0.83] (n=352) |
| accuracy_when_answered | 0.99 [0.97, 1.00] (n=280) |
| key_point_coverage | 0.72 [0.52, 0.92] (n=5) |
| numeric_accuracy | 0.82 [0.77, 0.86] (n=333) |
| citation_precision | 0.31 [0.25, 0.36] (n=280) |
| faithfulness | 0.99 [0.95, 1.00] (n=119) |
| abstention_precision | 0.34 [0.26, 0.43] (n=106) |
| abstention_recall | 1.00 [0.90, 1.00] (n=36) |
| hit@5 | 0.06 [0.04, 0.10] (n=308) |
| hit@10 | 0.10 [0.07, 0.14] (n=308) |
| mrr | 0.05 [0.03, 0.08] (n=308) |
| evidence_recall@10 | 0.10 [0.07, 0.13] (n=308) |

## By question type

| Type | correct | coverage | accuracy_when_answered | key_point_coverage | numeric_accuracy | citation_precision | faithfulness | abstention_precision | abstention_recall | hit@5 | hit@10 | mrr | evidence_recall@10 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| calculation | 0.86 [0.78, 0.91] (n=114) | 0.86 [0.78, 0.91] (n=114) | 1.00 [0.96, 1.00] (n=98) | — | 0.86 [0.78, 0.91] (n=114) | 0.24 [0.16, 0.34] (n=98) | 0.97 [0.84, 0.99] (n=32) | 0.00 [0.00, 0.19] (n=16) | — | 0.07 [0.03, 0.14] (n=101) | 0.07 [0.03, 0.14] (n=101) | 0.04 [0.01, 0.08] (n=101) | 0.07 [0.03, 0.12] (n=101) |
| comparison | 0.96 [0.90, 0.98] (n=118) | 0.97 [0.92, 0.99] (n=118) | 0.99 [0.95, 1.00] (n=114) | — | 0.96 [0.90, 0.98] (n=118) | 0.29 [0.21, 0.38] (n=114) | 1.00 [0.90, 1.00] (n=34) | 0.00 [0.00, 0.49] (n=4) | — | 0.00 [0.00, 0.04] (n=98) | 0.00 [0.00, 0.04] (n=98) | 0.01 [0.00, 0.03] (n=98) | 0.01 [0.00, 0.02] (n=98) |
| lookup | 0.61 [0.52, 0.70] (n=101) | 0.62 [0.53, 0.71] (n=101) | 0.98 [0.92, 1.00] (n=63) | — | 0.61 [0.52, 0.70] (n=101) | 0.39 [0.27, 0.51] (n=63) | 1.00 [0.90, 1.00] (n=35) | 0.00 [0.00, 0.09] (n=37) | — | 0.07 [0.03, 0.14] (n=92) | 0.15 [0.09, 0.24] (n=92) | 0.04 [0.02, 0.07] (n=92) | 0.15 [0.09, 0.23] (n=92) |
| narrative | 0.21 [0.09, 0.43] (n=19) | 0.26 [0.12, 0.49] (n=19) | 0.80 [0.38, 0.96] (n=5) | 0.72 [0.52, 0.92] (n=5) | — | 1.00 [1.00, 1.00] (n=5) | 1.00 [0.82, 1.00] (n=18) | 0.00 [0.00, 0.23] (n=13) | — | 0.41 [0.22, 0.64] (n=17) | 0.53 [0.31, 0.74] (n=17) | 0.40 [0.19, 0.61] (n=17) | 0.53 [0.29, 0.76] (n=17) |
| unanswerable | 1.00 [0.90, 1.00] (n=36) | — | — | — | — | — | — | 1.00 [0.90, 1.00] (n=36) | 1.00 [0.90, 1.00] (n=36) | — | — | — | — |

## Cost and latency

- Latency: p50 36816 ms · p95 90033 ms (n=350 uncached questions)
- Cache hits: 36 of 386 questions (excluded from latency)
- Tokens: 3,675,482
- Cost at list prices: $0.0000 (358 priced questions; local models are $0)

## Judge calibration

- Judge vs exact numeric truth: agreement 1.00, Cohen's κ 1.00 (n=101)
- Primary vs secondary judge agreement: 1.00 on 23 sampled questions
- Judge vs human labels (narrative, team notes): pending (0 of 40 labelled)

## Trajectory

The path the agent took: whether its first tool fits the question type, tool calls beyond the fewest an answer needs, identical calls repeated, and model switches within a role (a fallback mid-run).

| Type | n | Right first tool | Steps over minimum (mean) | Repeated calls (mean) | Model switches | Tokens p50 | Latency p50 |
|---|---|---|---|---|---|---|---|
| calculation | 114 | 100% | 1.60 | 0.00 | 0 | 9528 | 42.1 s |
| comparison | 118 | 100% | 1.02 | 0.00 | 0 | 9087 | 39.0 s |
| lookup | 100 | 67% | 0.36 | 0.00 | 0 | 5520 | 15.1 s |
| narrative | 18 | 83% | 1.11 | 0.00 | 0 | 12471 | 56.3 s |
| unanswerable | 36 | — | 3.72 | 0.00 | 0 | 11952 | 26.0 s |

## Incorrect answers (first 10)

- `calculation-006`
- `calculation-009`
- `calculation-015`
- `calculation-034`
- `calculation-038`
- `calculation-047`
- `calculation-051`
- `calculation-061`
- `calculation-063`
- `calculation-075`

## Retrieval coverage of the grader

42 questions unscorable for retrieval (a company's gold evidence couldn't be located, so hit@k is not computed rather than scored on one side): `calculation-047`, `calculation-049`, `calculation-051`, `calculation-057`, `calculation-058`, `calculation-068`, `calculation-070`, `calculation-123`, `calculation-125`, `calculation-129`, `calculation-133`, `calculation-150`, `calculation-152`, `comparison-039`, `comparison-041`, `comparison-042`, `comparison-048`, `comparison-052`, `comparison-053`, `comparison-057`, `comparison-061`, `comparison-063`, `comparison-065`, `comparison-067`, `comparison-076`, `comparison-122`, `comparison-123`, `comparison-127`, `comparison-133`, `comparison-139`, `comparison-142`, `comparison-149`, `comparison-150`, `lookup-042`, `lookup-046`, `lookup-048`, `lookup-074`, `lookup-075`, `lookup-118`, `lookup-130`, `lookup-142`, `narrative-902`

## Errors

- `lookup-070`
- `narrative-006`
