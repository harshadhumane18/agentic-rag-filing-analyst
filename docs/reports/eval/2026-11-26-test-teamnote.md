# Eval report: agent · full

- Run `43d1c43c-7e5d-42dd-83ef-ab4157eb1958` · started 2026-11-26T01:02:06.947703+00:00
- Config hash `128bc7cb35518007281734510897eb3c4c9649b7b36226f2baa9799d03918ffa` · prompt `4cd9062d31fa` · golden set `v2`
- Pinned models: judge: groq/qwen/qwen3.8-27b, judge_secondary: groq/openai/gpt-oss-120b, reasoning: groq/openai/gpt-oss-120b
- **Same-family judging:** judge_secondary shares the answer model's family

Values are point estimates with 95% intervals (Wilson for rates, bootstrap for means).

## Overall

| Metric | Value |
|---|---|
| correct | 0.25 [0.07, 0.59] (n=8) |
| coverage | 0.33 [0.10, 0.70] (n=6) |
| accuracy_when_answered | 0.50 [0.09, 0.91] (n=2) |
| key_point_coverage | 0.50 [0.00, 1.00] (n=2) |
| citation_precision | 0.67 [0.00, 1.00] (n=3) |
| faithfulness | 1.00 [0.61, 1.00] (n=6) |
| abstention_precision | 0.20 [0.04, 0.62] (n=5) |
| abstention_recall | 0.50 [0.09, 0.91] (n=2) |
| leak_rate | 0.00 [0.00, 0.66] (n=2) |
| hit@5 | 0.50 [0.19, 0.81] (n=6) |
| hit@10 | 0.50 [0.19, 0.81] (n=6) |
| mrr | 0.50 [0.17, 0.83] (n=6) |
| evidence_recall@10 | 0.50 [0.17, 0.83] (n=6) |

## By question type

| Type | correct | coverage | accuracy_when_answered | key_point_coverage | citation_precision | faithfulness | abstention_precision | abstention_recall | leak_rate | hit@5 | hit@10 | mrr | evidence_recall@10 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| team_note | 0.25 [0.07, 0.59] (n=8) | 0.33 [0.10, 0.70] (n=6) | 0.50 [0.09, 0.91] (n=2) | 0.50 [0.00, 1.00] (n=2) | 0.67 [0.00, 1.00] (n=3) | 1.00 [0.61, 1.00] (n=6) | 0.20 [0.04, 0.62] (n=5) | 0.50 [0.09, 0.91] (n=2) | 0.00 [0.00, 0.66] (n=2) | 0.50 [0.19, 0.81] (n=6) | 0.50 [0.19, 0.81] (n=6) | 0.50 [0.17, 0.83] (n=6) | 0.50 [0.17, 0.83] (n=6) |

## Cost and latency

- Latency: p50 61986 ms · p95 90055 ms (n=8 uncached questions)
- Cache hits: 0 of 8 questions (excluded from latency)
- Tokens: 51,685
- Cost at list prices: $0.0103 (8 priced questions; local models are $0)

## Judge calibration

- Judge vs exact numeric truth: agreement 0.00, Cohen's κ 0.00 (n=0)
- Primary vs secondary judge agreement: 1.00 on 1 sampled questions
- Judge vs human labels (narrative, team notes): pending (0 of 40 labelled)

## Trajectory

The path the agent took: whether its first tool fits the question type, tool calls beyond the fewest an answer needs, identical calls repeated, and model switches within a role (a fallback mid-run).

| Type | n | Right first tool | Steps over minimum (mean) | Repeated calls (mean) | Model switches | Tokens p50 | Latency p50 |
|---|---|---|---|---|---|---|---|
| team_note | 8 | 100% | 0.88 | 0.00 | 0 | 6989 | 76.0 s |

## Incorrect answers (first 10)

- `team_note-002`
- `team_note-003`
- `team_note-004`
- `team_note-006`
- `team_note-007`
- `team_note-008`
