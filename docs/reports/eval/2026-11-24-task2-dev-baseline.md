# Task 2: dev baseline with the strong model (golden v2, dev split)

Freeze plan Task 2, finished 2026-11-24. These are the "before" numbers for every later
comparison. **The bar in FREEZE-PLAN.md section 2 is judged on the test split (Task 8); dev numbers
are tuning context, not the result.** Every number below is copied from the report files or
queries named beside it.

## Runs

| Run | Pipeline | Questions | Pins | Report |
|---|---|---|---|---|
| `f5badb84-3a3d-407a-a1ed-4530e534b13c` | agent | dev, team notes excluded (145) | reasoning `nvidia/nvidia/nemotron-3-ultra-550b-a55b`, judge `groq/qwen/qwen3.8-27b`, judge_secondary `groq/openai/gpt-oss-120b` | [agent](2026-11-24-dev-agent.md), [failures](2026-11-24-dev-agent-failures.md) |
| `a741a10a-c27e-425e-add1-6e36d2e5d4a0` | hybrid | dev, team notes excluded (145) | same | [hybrid](2026-11-24-dev-hybrid.md) |
| `735c8b94-c42f-4cc1-bb1f-4fabbe8270c3` | agent | dev, team notes only (2) | reasoning `groq/openai/gpt-oss-120b`, judges as above, `--allow-same-family` | [team notes](2026-11-24-dev-teamnote.md) |
| `68a17c09-ae36-4eb7-8272-4b491e258b0c` | naive | dev, retrieval tier (no LLM) | — | hit@10 0.06 [0.03, 0.12] |
| `0af85190-4e10-48b8-9836-7136ae898c23` | hybrid | dev, retrieval tier (no LLM) | — | hit@10 0.19 [0.13, 0.27] (n = 115 scorable) |

- Void: `1bdf67b4-…` (judge `max_tokens` bug, 7 questions) and `77644629-…` (2026-11-02 test-split run
  with the old local 7B setup, 1 question). Both kept, `status = aborted`, `summary.void = true`.
- Headline numbers come from the main run (team notes excluded); team notes are reported on their
  own (NVIDIA's trial terms forbid confidential data, so team-note questions run only on Groq).

## Against the bar (agent, `f5badb84`; dev split, so context only)

| Metric | Today (7B, v1) | Must hit | Impressive | Dev agent [95% CI] (n) | Source |
|---|---|---|---|---|---|
| Faithfulness | 0.88 | 0.93 | 0.97 | 0.96 [0.86, 0.99] (49) | agent report |
| Cross-team leak | 0 | 0 | 0 | 0.00 [0.00, 0.79] (1) | team-note report |
| Accuracy when answered | 0.57 | 0.80 | 0.90 | 0.97 [0.92, 0.99] (103) | agent report |
| Correct overall | 0.38 | 0.60 | 0.70 | 0.79 [0.71, 0.85] (145) | agent report |
| Numeric accuracy | 0.28 | 0.60 | 0.75 | 0.80 [0.72, 0.86] (123) | agent report |
| Lookup correct | 0.50 | 0.80 | 0.90 | 0.82 [0.70, 0.90] (51) | agent report |
| Calculation correct | 0.11 | 0.55 | 0.70 | 0.63 [0.47, 0.77] (38) | agent report |
| Comparison correct | 0.12 | 0.50 | 0.65 | 0.94 [0.81, 0.98] (34) | agent report |
| Narrative correct | 0.15 | 0.50 (beats hybrid) | 0.60 | 0.25 [0.07, 0.59] (8); hybrid 0.38 | agent, hybrid reports |
| Citation precision | 0.38 | 0.70 | 0.80 | 0.36 [0.27, 0.45] (103) | agent report |
| hit@10 | 0.24 | 0.45 | 0.55 | agent 0.15 [0.10, 0.23] (114); hybrid retrieval tier 0.19 [0.13, 0.27] (115) | agent report; run `0af85190` |
| Abstention recall | 0.93 | 0.90 | 0.95 | 1.00 [0.78, 1.00] (14) | agent report |
| Abstention precision | 0.28 | 0.60 | 0.75 | 0.33 [0.21, 0.48] (42) | agent report |
| Latency p95 | 90 s | ≤ 20 s | ≤ 12 s | 72.7 s (105 questions without cache hits) | `split2.sh`, below |
| Agent vs hybrid (paired) | — | CI above 0 overall | CI above 0 on every type | overall Δ +0.52 [+0.42, +0.62]; narrative Δ −0.12 [−0.50, +0.25] | compare, below |

Below must-hit on dev: narrative, citation precision, hit@10, abstention precision, latency.
Team notes (run `735c8b94`): correct 0 of 2 (`team_note-005` abstained, `team_note-009` judged
wrong); leak 0.

## Results by question type (correct, [95% CI], n)

| Type | Agent `f5badb84` | Hybrid `a741a10a` |
|---|---|---|
| lookup | 0.82 [0.70, 0.90] (51) | 0.27 [0.17, 0.41] (51) |
| calculation | 0.63 [0.47, 0.77] (38) | 0.18 [0.09, 0.33] (38) |
| comparison | 0.94 [0.81, 0.98] (34) | 0.00 [0.00, 0.10] (34) |
| narrative | 0.25 [0.07, 0.59] (8) | 0.38 [0.14, 0.69] (8) |
| unanswerable | 1.00 [0.78, 1.00] (14) | 1.00 [0.78, 1.00] (14) |
| all | 0.79 [0.71, 0.85] (145) | 0.26 [0.20, 0.34] (145) |

## Agent vs hybrid, paired (ADR-0015; [file](2026-11-24-dev-agent-vs-hybrid.md))

`scripts.evals compare --a a741a10a (hybrid) --b f5badb84 (agent) --by-type`; pairs are questions
scored in both runs (143: hybrid's 2 `error` rows drop out).

| Type | n | Hybrid | Agent | Δ correct | 95% paired CI | p | Reading |
|---|---|---|---|---|---|---|---|
| all | 143 | 0.27 | 0.78 | +0.52 | [+0.42, +0.62] | 0.000 | agent better |
| lookup | 50 | 0.28 | 0.82 | +0.54 | [+0.38, +0.68] | 0.000 | agent better |
| calculation | 37 | 0.19 | 0.62 | +0.43 | [+0.22, +0.65] | 0.002 | agent better |
| comparison | 34 | 0.00 | 0.94 | +0.94 | [+0.85, +1.00] | 0.000 | agent better |
| narrative | 8 | 0.38 | 0.25 | −0.12 | [−0.50, +0.25] | 1.000 | not detectable at this n |
| unanswerable | 14 | 1.00 | 1.00 | +0.00 | [+0.00, +0.00] | 1.000 | not detectable at this n |

Other paired metrics (all types): faithful −0.04 [−0.11, +0.00] (n=47); hit@10 −0.04 [−0.13, +0.04]
(n=112); calculation hit@10 −0.21 [−0.35, −0.06] (agent fetches XBRL facts instead of passages).

## Top failure causes (agent; [failures](2026-11-24-dev-agent-failures.md))

31 of 145 failed:

| Failure mode | Count | calculation | comparison | lookup | narrative |
|---|---|---|---|---|---|
| Answer drafted, every claim failed verification | 22 | 11 | | 8 | 3 |
| Model judged the evidence insufficient | 6 | 3 | 1 | 1 | 1 |
| Answered, judged incorrect or incomplete | 2 | | | | 2 |
| Verified inputs, not the computed value | 1 | | 1 | | |

- Calculations: every question whose answer is a **negative** change failed (12 of 12; interim
  count at 38 calculations, `freeze-progress.md`): Nemotron writes "decreased by approximately
  5.61%", the verifier's number parser drops the sign, the claim is removed. This is Task 3.
- 3 calculations (2 CAGR) and 1 narrative ran out of the 90 s time budget (`time_budget_exhausted`).

## Latency (seconds per question; `scratchpad/split2.sh`, from `eval_results` + `llm_calls`)

Model = answering calls (not cache hits); retry waits = the gap before a retry attempt; own = the
rest of the pipeline. Judge calls are outside pipeline latency.

| Run | Subset | n | Total p50 / p95 | Model p50 / p95 | Retry waits p50 / p95 | Own p50 / p95 |
|---|---|---|---|---|---|---|
| agent `f5badb84` | no cache hits | 105 | 32.3 / 72.7 | 30.9 / 66.6 | 0.0 / 7.5 | 0.2 / 0.9 |
| agent `f5badb84` | all scored | 145 | 29.2 / 78.2 | 29.8 / 74.1 | 0.0 / 14.4 | 0.2 / 0.9 |
| hybrid `a741a10a` | no cache hits | 139 | 8.6 / 42.7 | 7.4 / 29.9 | 0.0 / 13.7 | 0.0 / 0.1 |
| hybrid `a741a10a` | all scored | 143 | 8.6 / 43.6 | 7.4 / 41.3 | 0.0 / 20.9 | 0.0 / 0.1 |

NVIDIA rate setting: agent questions 1–96 at 35 requests/min (`llm.yaml`, 2026-11-22), 97–145 at
20/min (2026-11-24); hybrid all at 20/min. Each column's p50/p95 is taken separately, so the parts
don't add up to the total.

## Tokens and providers (`llm_calls` in each run's time window; successful calls)

| Run | Provider / model | Role | Calls | Tokens | Per question |
|---|---|---|---|---|---|
| `f5badb84` | nvidia / nemotron-3-ultra-550b-a55b | reasoning | 686 | 1,422,532 | 9,810.6 |
| `f5badb84` | groq / qwen3.8-27b | judge | 49 | 48,479 | 334.3 |
| `f5badb84` | groq / gpt-oss-120b | judge_secondary | 11 | 5,981 | 41.2 |
| `a741a10a` | nvidia / nemotron-3-ultra-550b-a55b | reasoning | 151 | 469,584 | 3,238.5 |
| `a741a10a` | groq / qwen3.8-27b | judge | 47 | 51,495 | 355.1 |
| `a741a10a` | groq / gpt-oss-120b | judge_secondary | 10 | 6,710 | 46.3 |
| `735c8b94` | groq / gpt-oss-120b | reasoning | 8 | 13,962 | 6,981.0 |
| `735c8b94` | groq / qwen3.8-27b | judge | 1 | 624 | 312.0 |

- **Only nvidia and groq appeared.** Errors (retried or paused): `f5badb84` nvidia 369, groq qwen 7;
  `a741a10a` nvidia 122, groq qwen 34.
- Totals of these three runs: NVIDIA 1,892,116 tokens; Groq 127,251 tokens (Qwen 100,598).
- **Judge quota:** the Qwen judge used 334–355 tokens per question. Task 8 (396 questions × naive,
  hybrid, agent) would need about 400K Qwen tokens [EST: 1,188 questions × ~347], about two days at
  200K/day. The judge quota will slow Task 8; NVIDIA's throttling slows every run.

## Errors and skipped questions

- Hybrid `a741a10a`, counted as wrong: `calculation-072` ("judge returned invalid JSON", Groq
  `json_validate_failed`, twice: before and after a resume); `lookup-064` (NVIDIA returned 6
  malformed replies in a row).
- Agent `f5badb84`: none at the end (paused questions were redone on resume).
- Retrieval-unscorable (gold evidence not located for a company): 17 questions in the agent run
  (listed in its report).

## LLM config used (sha256 of the file)

| Run | Questions | File | sha256 |
|---|---|---|---|
| `f5badb84` | 1–55 | `backend/config/llm.yaml` @ 749598f | `dbd2ac2f6b23…84fe` |
| `f5badb84` | 56–96 | copy, nvidia `max_attempts` 8 | `92bfeb05d013…1b30` |
| `f5badb84` | 97–102 | copy of llm.yaml @ 1017cde + nvidia 20 rpm | `509f8b8fd428…83d2` |
| `f5badb84` | 103–145 | the above + Qwen 8,000 tokens/min | `254e04d53c06…2e13` |
| `735c8b94` | 1–2 | `backend/config/llm.eval.yaml` @ 6808faa | `8db06b21860f…3775` |
| `a741a10a` | 1–45 | `backend/config/llm.eval.yaml` @ 6808faa | `8db06b21860f…3775` |
| `a741a10a` | 46–145 | `backend/config/llm.eval.yaml` @ 4b8794f | `7e7215b311b2…6b29` |

The files differ only in request pacing and retry counts, never in which model answers or what it is
asked.

> **Correction (2026-11-24, evening).** This section first said the files change speed only, so the
> runs stay comparable. That was not checked and is not fully true: waits and retries inside an LLM
> call count against the agent's 90 s budget (`agent/nodes.py` `_within`), so pacing, retries and
> NVIDIA throttling can turn an answer into a `time_budget_exhausted` abstention. 6 of the 145 agent
> answers ended that way; `comparison-140` saw 29 NVIDIA errors. The code also changed between
> questions 96 and 97 (judge, grader, retry waits; `numeric_match` re-graded the first 96 with 0
> changes).
>
> Also corrected: of the 12 negative-change calculations, **11** were removed by the verifier and 1
> (`calculation-151`) timed out; 14 calculations failed in all (11 verification, 3 time-outs).

## Code changed during Task 2 (all committed, not pushed)

`9a2eb9a` judge `max_tokens` 2000 · `8d2ece4` sign-aware grading · `1017cde` growing retry waits ·
`6808faa` eval config + Qwen pacing · `a1268ba` `failures` reads the run's golden set ·
`4b8794f` eval config gives Groq 6 attempts.
