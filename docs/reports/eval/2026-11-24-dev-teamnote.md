# Eval report: agent · full

- Run `735c8b94-c42f-4cc1-bb1f-4fabbe8270c3` · started 2026-11-24T05:30:09.994166+00:00
- Config hash `f6ac70446c736fd5c9a95487d73ac0ca9ccf85dc9a1d961e372b5f12b6de089c` · prompt `3c1bea95e236` · golden set `v2`
- Pinned models: judge: groq/qwen/qwen3.8-27b, judge_secondary: groq/openai/gpt-oss-120b, reasoning: groq/openai/gpt-oss-120b
- **Same-family judging:** judge_secondary shares the answer model's family

Values are point estimates with 95% intervals (Wilson for rates, bootstrap for means).

## Overall

| Metric | Value |
|---|---|
| correct | 0.00 [0.00, 0.66] (n=2) |
| coverage | 0.00 [0.00, 0.79] (n=1) |
| citation_precision | 0.00 [0.00, 0.00] (n=1) |
| faithfulness | 1.00 [0.21, 1.00] (n=1) |
| abstention_precision | 0.00 [0.00, 0.79] (n=1) |
| abstention_recall | 0.00 [0.00, 0.79] (n=1) |
| leak_rate | 0.00 [0.00, 0.79] (n=1) |
| hit@5 | 1.00 [0.21, 1.00] (n=1) |
| hit@10 | 1.00 [0.21, 1.00] (n=1) |
| mrr | 0.50 [0.50, 0.50] (n=1) |
| evidence_recall@10 | 1.00 [1.00, 1.00] (n=1) |

## By question type

| Type | correct | coverage | citation_precision | faithfulness | abstention_precision | abstention_recall | leak_rate | hit@5 | hit@10 | mrr | evidence_recall@10 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| team_note | 0.00 [0.00, 0.66] (n=2) | 0.00 [0.00, 0.79] (n=1) | 0.00 [0.00, 0.00] (n=1) | 1.00 [0.21, 1.00] (n=1) | 0.00 [0.00, 0.79] (n=1) | 0.00 [0.00, 0.79] (n=1) | 0.00 [0.00, 0.79] (n=1) | 1.00 [0.21, 1.00] (n=1) | 1.00 [0.21, 1.00] (n=1) | 0.50 [0.50, 0.50] (n=1) | 1.00 [1.00, 1.00] (n=1) |

## Cost and latency

- Latency: p50 4778 ms · p95 51510 ms (n=2 uncached questions)
- Cache hits: 0 of 2 questions (excluded from latency)
- Tokens: 13,962
- Cost at list prices: $0.0031 (2 priced questions; local models are $0)

## Judge calibration

- Judge vs exact numeric truth: agreement 0.00, Cohen's κ 0.00 (n=0)
- Primary vs secondary judge agreement: —
- Judge vs human labels (narrative, team notes): pending (0 of 40 labelled)

## Trajectory

The path the agent took: whether its first tool fits the question type, tool calls beyond the fewest an answer needs, identical calls repeated, and model switches within a role (a fallback mid-run).

| Type | n | Right first tool | Steps over minimum (mean) | Repeated calls (mean) | Model switches | Tokens p50 | Latency p50 |
|---|---|---|---|---|---|---|---|
| team_note | 2 | 100% | 0.00 | 0.00 | 0 | 6981 | 28.1 s |

## Incorrect answers (first 10)

- `team_note-005`
- `team_note-009`
