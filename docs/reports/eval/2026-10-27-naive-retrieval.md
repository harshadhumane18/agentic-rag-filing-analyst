# Eval report: naive · retrieval

- Run `7cda4cbc-5f9b-4f1e-bc9e-c52cc7d47e21` · started 2026-10-27T06:37:07.531701+00:00
- Config hash `7f473c2b5a41c4ffd7bf8a29ad4de599ca512132661f8410f0512a1078925fe3` · golden set `v1`
- Pinned models: judge: groq/openai/gpt-oss-120b, judge_secondary: ollama/qwen3:4b, reasoning: groq/openai/gpt-oss-120b

Values are point estimates with 95% intervals (Wilson for rates, bootstrap for means).

## Overall

| Metric | Value |
|---|---|
| hit@5 | 0.09 [0.05, 0.16] (n=112) |
| hit@10 | 0.11 [0.06, 0.18] (n=112) |
| mrr | 0.07 [0.03, 0.11] (n=112) |

## By question type

| Type | hit@5 | hit@10 | mrr |
|---|---|---|---|
| calculation | 0.00 [0.00, 0.12] (n=27) | 0.00 [0.00, 0.12] (n=27) | 0.00 [0.00, 0.00] (n=27) |
| comparison | 0.00 [0.00, 0.14] (n=23) | 0.00 [0.00, 0.14] (n=23) | 0.00 [0.00, 0.00] (n=23) |
| lookup | 0.03 [0.01, 0.17] (n=30) | 0.07 [0.02, 0.21] (n=30) | 0.02 [0.00, 0.04] (n=30) |
| narrative | 0.24 [0.11, 0.43] (n=25) | 0.28 [0.14, 0.48] (n=25) | 0.20 [0.07, 0.35] (n=25) |
| team_note | 0.43 [0.16, 0.75] (n=7) | 0.43 [0.16, 0.75] (n=7) | 0.31 [0.03, 0.63] (n=7) |
| unanswerable | — | — | — |

## Cost and latency

- Latency: p50 0 ms · p95 0 ms
- Tokens: 0
