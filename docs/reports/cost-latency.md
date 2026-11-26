# Cost and latency

Each section is dated. The first measurements were made 2026-10-28 on the development laptop (RTX 4050 6 GB, local Postgres). The queries behind each number are listed at the end. "As-if-paid" cost uses the list prices in `config/llm.yaml`. The actual spend is $0: free tiers and a local model.

## Freeze test run (2026-11-26)

The agent on the golden v2 test split ([report](eval/2026-11-26-test-agent.md), run `137443fa`, 388 questions). Answer
model `nvidia/nemotron-3-ultra-550b-a55b` on NVIDIA's free endpoint, paced at 20 requests/min
(`config/llm.eval.yaml`); judges on Groq's free tier. Measured on the development laptop, reranker on the GPU.

| Measure | Value |
|---|---|
| Per question, p50 / p95 (350 questions without a cache hit) | 36.8 s / 89.9 s |
| Model time per question, p50 / p95 | 36.7 s / 81.5 s |
| Retry waits per question, p95 | 0.4 s |
| Own time per question (pipeline minus model and retries), p50 / p95 | 0.2 s / 15.0 s |
| NVIDIA answer-model call, p50 / p95 (1,804 ok calls) | 4.7 s / 18.6 s |
| Groq judge call (qwen3.8-27b), p50 / p95 (125 ok calls) | 1.4 s / 2.6 s |
| Tokens per question, mean / median (386 scored) | 9,522 / 9,113 |
| Cost at configured prices | $0 (the NVIDIA trial is priced $0 in `config/llm.yaml`) |

The report's own p95 is 90,033 ms (90.0 s, `scripts.evals report`); the split above comes from a
per-question SQL split of `llm_calls` (a local script, not in the repo) and gives 89.9 s on the same 350 questions. The agent has a 90 s budget, and that budget
includes provider waits and retries, so p95 sits at the budget. Questions are matched to calls by time window.
Team-note run (`43d1c43c`, 8 questions, Groq gpt-oss-120b): p50 76.0 s / p95 90.1 s; model time p50 3.1 s, so most of
its time is not model time (not investigated). Cost at list prices for that run: $0.0103.

## M9 full runs (2026-11-01)

Eval reports now exclude any question that had an LLM cache hit from latency, and price every call at list prices ([agent](eval/2026-11-01-full-agent.md), [hybrid](eval/2026-11-01-full-hybrid.md), [naive](eval/2026-11-01-full-naive.md)).

| Pipeline | p50 / p95 (uncached questions) | n | Tokens (143 questions) |
|---|---|---|---|
| Naive | 7.9 s / 17.5 s | 143 | 390K |
| Hybrid | 8.1 s / 24.0 s | 136 | 408K |
| Agent | 31.8 s / 61.9 s | 13 | 1.43M |

The agent run reused the cache of an earlier run on the same requests, so only 13 of its questions were fully uncached. The superseded first M9 agent run measured **26.2 s / 52.3 s on 97 uncached questions**, the better-sampled figure. The cache-disabled smoke run below remains the controlled measurement. Cost at list prices is $0: the answer model is local, and the judge isn't part of the pipeline cost.

## End to end, per question (agent)

A fresh smoke run (`d25b5925`): 20 questions with the **LLM cache disabled**, answered and judged by the local `qwen2.5:7b-instruct`. Latency is the agent pipeline only (guards → plan → tools → answer → verify), not the judge.

| Measure | Value |
|---|---|
| Latency p50 / p95 | **28.3 s / 43.8 s** (min 0.005 s for a guard refusal, max 50.0 s) |
| LLM calls per question | 5.2 (103 reasoning calls / 20 questions) |
| Tokens per question | 9,770 mean, 6,957 median. About 95% are input (evidence is passed to the model), 5% output. |
| Correct on this run | 10 / 20 (0.50, 95% CI 0.30–0.70) |

**On a hosted model** (gpt-oss-120b on Groq), per-call latency is about 5× lower: p50 0.9 s / p95 1.3 s vs 5.0 s / 15.8 s locally (table below). That puts a typical question at roughly **5–8 s**. This is an **estimate** from per-call latency × calls per question, plus about 1 s of tools and verification. One live end-to-end lookup through the app took 3.0 s. The production-model eval run will replace this estimate with a measurement.

## Per LLM call (all recorded calls, cache hits excluded)

| Provider / model | Role | Calls | p50 | p95 |
|---|---|---:|---:|---:|
| ollama / qwen2.5:7b-instruct (local GPU) | reasoning | 1,078 | 5.0 s | 15.8 s |
| groq / gpt-oss-120b | reasoning | 83 | 0.91 s | 1.33 s |
| groq / gpt-oss-20b | fast (rewrite) | 143 | 0.91 s | 3.38 s |
| groq / gpt-oss-20b | judge | 194 | 0.76 s | 1.32 s |
| ollama / qwen2.5:7b-instruct | fast (follow-up rewrite) | 16 | 1.05 s | 2.13 s |

Retrieval itself has a p95 of 39 ms with the default stages ([retrieval benchmark](eval/2026-10-27-retrieval-benchmark.md)).

## Cost per question (as if paid)

| Answer model | Price (in / out per 1M tokens) | Cost per question | 1,000 questions |
|---|---|---:|---:|
| gpt-oss-120b (Groq) | $0.15 / $0.75 | **$0.0018** | $1.76 |
| gemini-flash-latest | $0.30 / $2.50 | $0.0040 | $4.01 |
| qwen2.5-7b (local) | $0 | $0 (electricity) | $0 |

Calculated from 9,282 input + 488 output tokens per question. A full 143-question eval, including judging, costs about $0.30 as if paid.

**What actually limits throughput is the free tier, not cost.** Groq's free gpt-oss-120b allows 200K tokens/day and 8K tokens/minute. At about 9.8K tokens per question that is roughly **20 questions/day** and **under 1 question/minute**. That is why the development evals ran on the local model ([ADR-0003](../adr/0003-llm-routing-and-fallback.md)). The LLM cache makes reruns of public questions free.

## How to reproduce

```sql
-- end to end (eval run)
select percentile_cont(array[0.5,0.95]) within group (order by latency_ms), avg(tokens)
from eval_results where run_id = 'd25b5925-93c1-476d-99f6-97b9dc77bfc8';
-- per call
select provider, model, role, count(*),
       percentile_cont(0.5) within group (order by latency_ms),
       percentile_cont(0.95) within group (order by latency_ms)
from llm_calls where status = 'ok' group by 1, 2, 3;
```

The run itself:

```bash
FA_LLM_CACHE_ENABLED=false python -m filing_analyst.scripts.evals run --tier smoke --pipeline agent \
  --pin reasoning=ollama/qwen2.5:7b-instruct --pin judge=ollama/qwen2.5:7b-instruct \
  --pin judge_secondary=ollama/qwen2.5:7b-instruct
```

Live counters are on `/metrics`: `fa_llm_call_seconds`, `fa_llm_tokens_total`, `fa_llm_cost_usd_total` and `fa_agent_run_seconds`.
