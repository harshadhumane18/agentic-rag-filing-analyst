# Freeze progress log

Written by the Claude Code session while the owner is away (2026-11-22). Every number is copied
from command output or a report file, with its run id or path. Estimates are marked [EST]; things
not measured say "not measured".

Pins (fixed): reasoning=nvidia/nvidia/nemotron-3-ultra-550b-a55b, judge=groq/qwen/qwen3.8-27b,
judge_secondary=groq/openai/gpt-oss-120b. Golden v2, dev split only.

---

## 2026-11-22 20:26 IST — Task 2, steps 1–2 (setup and start)

**Done**
- Retrieval tier on dev, no LLM (0 rows in `llm_calls` in the runs' windows):
  - naive `68a17c09-ae36-4eb7-8272-4b491e258b0c`: hit@10 0.06 [0.03, 0.12]
  - hybrid `0af85190-4e10-48b8-9836-7136ae898c23`: hit@10 0.19 [0.13, 0.27] (n = 115 scorable)
- First agent run `1bdf67b4-4a2b-4c14-855a-1747e81896eb` **void**: stopped after 7 questions, 2 of
  them `error` from the Qwen judge (`json_validate_failed`). Cause, reproduced 3/3: the judge
  call's `max_tokens=400` was used up by Qwen's reasoning (558 reasoning tokens on a successful
  retry with 2000), so no JSON was written. Marked `aborted` with `summary.void = true` and the
  reason.
- Judge fix (owner's option A): `evals/judges.py` judge `max_tokens` 400 → 2000, test first
  (`test_the_judge_has_room_to_reason_before_its_json` failed `assert 400 == 2000`, then passed).
  Eval + LLM unit tests: 228 passed; ruff, ruff format, mypy clean. Image rebuilt and checked.
- New main agent run started: `f5badb84-3a3d-407a-a1ed-4530e534b13c`, pins verified in
  `eval_runs.pins`, golden_hash ends `:dev:exclude=team_note`.

**Judge load (counted from the golden set, `needs_judge` / `in_secondary_sample`)**
- Main run (145 questions): 49 primary judge calls (calculation 14, comparison 10, lookup 17,
  narrative 8), 11 secondary.
- Team-note run (2 questions): 1 primary judge call, 0 secondary.
- Qwen tokens for the main run [EST]: ~75K–155K, from avg chunk 1,067 chars (p90 1,595, `chunks`
  table) and ~700 output tokens per judge call (one test call). To be replaced by the measured
  value.

**Open questions for the owner**
1. Run `77644629-252f-4770-981c-6250462cf2c0` is an **agent run on the v2 test split** from
   2026-11-02 with `ollama/qwen2.5:7b-instruct`, still `status = running`. Not started in this
   session and not touched. Should it be marked aborted/void so the test split's "run once" record
   is clean?

---

## 2026-11-22 21:04 IST — Task 2, step 2 (main run: two short pauses)

**What happened** (run `f5badb84-3a3d-407a-a1ed-4530e534b13c`, from `eval_results` and `llm_calls`)
- 15:29:05 UTC, after 49 results: the Qwen judge got `rate_limited` 3 times in a row (attempts at
  15:28:32, 15:28:59, 15:29:05), so the runner paused cleanly. A 16-token test call to Groq right
  after returned HTTP 200 with headers `x-ratelimit-limit-tokens: 8000`,
  `x-ratelimit-remaining-tokens: 7981`, `x-ratelimit-limit-requests: 1000`,
  `x-ratelimit-remaining-requests: 994`: a per-minute limit, not the daily quota. Resumed.
- 15:32:11 UTC, after 53 results: NVIDIA returned `rate_limited` 3 times within 0.7 s on
  `comparison-069` (saved as `provider_unavailable`), so the runner paused again. A tiny NVIDIA test
  call right after returned HTTP 200: the trial is alive.
- Cause of the fast give-up: NVIDIA sends no `Retry-After`, and `llm/resilience.py`
  `backoff_delay` waits at most 0.5 s, then 1 s, so all 3 attempts are spent in about 1 s.
- `config/llm.yaml` has no `limits` row for `groq/qwen/qwen3.8-27b`, so the client has no token
  bucket for the Qwen judge and draws 429s at Groq's 8K tokens/min instead of waiting.
- A resume re-runs every question that isn't `scored` (`evals/runner.py`, `done` = scored only),
  so a pause loses nothing; the NVIDIA calls made before the pause come back from the cache.
- Action (no code change): a resume loop (`systemd-run` unit `fa-eval-agent-dev-main2c`) re-runs
  the same run id after a pause, only if the pause is a plain `rate_limited`, waits 90 s between
  tries, and gives up after 15 resumes.

**Measured so far** (at 12 questions, `split.sh` over the run's time window)
- Qwen judge: 6 calls, 4,672 tokens, 779 tokens/call. gpt-oss-120b: 2 calls, 881 tokens.
- Latency on the 4 questions with no cache hit: p50 total 38.0 s, of which model 37.8 s, own 0.2 s.
- The first questions reused cached NVIDIA replies from the void run `1bdf67b4` (42 `cache_hit`
  rows), so their latency is near 0; latency is reported on questions without cache hits.

**Open questions for the owner**
2. Should the LLM client wait longer on a 429 without `Retry-After` (for example 5–20 s), and
   should `groq/qwen/qwen3.8-27b` get a `limits` row (`tokens_per_min: 8000`) so the client waits
   instead of drawing 429s? Both are small TDD changes; I have not made them, because the plan
   doesn't cover client behaviour and the resume loop works around it.

---

## 2026-11-22 21:11 IST — Task 2 (run keeps pausing on NVIDIA 429s) and Task 3 (diagnosis, code)

**Task 2: NVIDIA retry override (eval runs only, no repo change)**
- The resume loop paused on NVIDIA `rate_limited` at 15:33 and 15:36 UTC, gaining 1–2 questions
  per resume (log `scratchpad/agent-dev-main2c.log`), so 15 resumes could not finish 145 questions.
- A retry 2 s after a 429 succeeded (15:31:28 error, 15:31:31 ok, `llm_calls`), so the 429s are
  short. The run now mounts a copy of the committed `config/llm.yaml` with one change, `nvidia`
  `max_attempts: 3 → 8`, via `FA_LLM_CONFIG_PATH` (checked inside the container: nvidia 8, groq 3).
  `llm.yaml` is not part of the run's config hash (`evals/runner.py` `config_hash`: pipeline,
  golden, pins, tier, corpus) and retries don't change answers. Unit `fa-eval-agent-dev-main2d`.

**Task 3 diagnosis** (interim, run `f5badb84`, 38 calculation questions scored, golden v2 dev)

| Expected result | Template | n | Outcome |
|---|---|---|---|
| negative | yoy_growth | 9 | wrong: abstained, "insufficient verified evidence" |
| negative | yoy_growth | 1 | wrong: time_budget_exhausted |
| negative | fcf | 1 | wrong: abstained, "insufficient verified evidence" |
| negative | cagr | 1 | wrong: abstained, "insufficient verified evidence" |
| positive | yoy_growth | 11 | correct |
| positive | fcf | 7 | correct |
| positive | op_margin | 6 | correct |
| positive | cagr | 2 | wrong: time_budget_exhausted |

- Comparison: 16 of 16 correct at that point. Formula templates and "state the computed value /
  name the leader" (plan Task 3 steps 1–2) already work with Nemotron on this data: no failure is
  a wrong formula or a missing final value. So Task 3 targets the sign bug below.
- Root cause (verified): Nemotron's cached drafts say "Cisco's total revenue **decreased by
  approximately 5.61%**", "Walmart's net income shrank by approximately 14.58%", and once
  "changed by -5.605459840696164777711498649%". The number parser
  (`answers/numbers.py` `_NUM`) treats only parentheses as negative and drops a leading minus
  sign, so every one of these parses as +5.61 and can't match the sandbox's -5.6054: the claim is
  removed, nothing is left, the agent abstains.

**Task 3 code (TDD, uncommitted until the keep rule says KEEP)**
1. `answers/numbers.py`: a minus sign (`-` or U+2212) right before a figure, not inside a range or a
   word ("2023-2024", "Q3-2024", "pre-2020"), makes it negative.
2. `agent/verify.py`: a claim with a decrease word may match a **negative calculation** by its size
   ("decreased by 5.61%" vs -5.6054); the existing direction check still requires evidence of a
   decrease. Facts and passages are unchanged.
3. `agent/nodes.py` `ANSWER_SYSTEM`: "write a decrease as a negative number, e.g. 'changed by -5.6%
   (a decrease)'", because the grader reads "decreased by 5.61%" as +5.61.
- Tests: 7 new tests failed first (`test_numbers.py`, `test_verify.py`), then 1 prompt test failed
  first (`test_prompts.py`); after the change all 539 unit tests pass; ruff, ruff format, mypy clean.

**Measurement note**: the parser is also used by the grader (`numeric_match`) and the gold locator
(`evals/locate.py`). Before keeping the change I will (a) re-grade the Task 2 run's stored answers
with the old and new parser and list every grade that changes, and (b) re-run the free retrieval
tier and compare `gold_n` per question with `0af85190`, to show whether gold chunks changed.

**Open questions for the owner**
3. Grader: should `numeric_match` accept "decreased by 5.61%" for an expected -5.61 (direction
   word + size)? Today it reads +5.61 and marks it wrong, and it also accepts "decreased by 5%" for
   an expected +5. I have **not** changed the grader's rule; the prompt asks for a signed number.

---

## 2026-11-23 11:13 IST — Task 2 stopped on NVIDIA throttling; overnight suspend

**NVIDIA throttling (run `f5badb84`, stopped at 96 of 145 scored, 1 `provider_unavailable`)**
- With 8 attempts per call the resume loop still paused 15 times (log
  `scratchpad/agent-dev-main2d.log`, 15:40–16:33 UTC) and gave up ("15 resumes used, stopping").
- NVIDIA calls per 10 minutes (`llm_calls`, provider nvidia, from 14:55 UTC):

  | UTC | ok | error | requests |
  |---|---|---|---|
  | 14:50 | 25 | 3 | 28 |
  | 15:00 | 66 | 2 | 68 |
  | 15:10 | 70 | 3 | 73 |
  | 15:20 | 60 | 3 | 63 |
  | 15:30 | 41 | 19 | 60 |
  | 15:40 | 40 | 59 | 99 |
  | 15:50 | 25 | 67 | 92 |
  | 16:00 | 32 | 53 | 85 |
  | 16:10 | 35 | 60 | 95 |
  | 16:20 | 33 | 51 | 84 |
  | 16:30 | 22 | 43 | 65 |

- From about 15:30 UTC NVIDIA accepted only ~2–4 calls a minute while we sent ~6–10 (all
  attempts), far under the account's "up to 40 rpm". Treated as **repeated failures**: stopped
  NVIDIA runs per the owner's rule. The run is resumable (`--run-id f5badb84-…`); nothing is lost.
- Totals in the run window at the stop (`monitor.sh`): nvidia ok 449 calls / 860,290 tokens,
  error 363, cache_hit 88; groq qwen judge ok 33 / 31,439 tokens, error 4; groq gpt-oss-120b ok 9 /
  4,854 tokens. Only nvidia and groq.

**Overnight: no work done (22:10 → 11:12 IST)**
- I started `make lint && make test` for the judge fix at 22:08 (Task 3 code stashed first, so the
  tests cover only the committed change; the first try failed at once: `sh` has no `pipefail`).
- 22:10:22 `systemd-logind: Lid closed. Suspending...` — `systemd-inhibit --what=sleep:idle` does
  not block the lid switch. The laptop slept until the morning; after resume the test unit was
  killed by the OOM killer at 11:12:16 (`fa-make-test-judge2.service: A process of this unit has
  been killed by the OOM killer`). Its leftover testcontainers Postgres was removed.
- Fix: long jobs now use `--what=sleep:idle:handle-lid-switch`. `make lint && make test` restarted
  at 11:13.
- Image `filing-analyst-backend:task2-baseline` (= the `:local` image used by `f5badb84`) is
  tagged so Task 2 can resume with the same prompt/config hash after Task 3 code is built.

---

## PAUSED — 2026-11-23 11:19 IST (owner's request)

**Where I was:** Task 2 (dev baseline), step 2 (main agent run), blocked on NVIDIA throttling.
While blocked I was running `make lint` + the test suite (split into parts) for the judge fix.

**Stopped**
- Test job `fa-test-parts-judge` (systemd unit) and its `systemd-inhibit` lock. At the stop:
  `make lint` passed; `tests/unit` 526 passed; `tests/contract` 7 passed, 3 deselected;
  `tests/security` was running. Its leftover testcontainers Postgres was removed.
- No eval run was running (the resume loop for `f5badb84` had already stopped on 2026-11-22).
- This project's containers stopped with `docker compose stop` (data kept).

**Finished**
- Task 2 step 1: retrieval tier on dev, naive `68a17c09-ae36-4eb7-8272-4b491e258b0c` (hit@10 0.06
  [0.03, 0.12]) and hybrid `0af85190-4e10-48b8-9836-7136ae898c23` (hit@10 0.19 [0.13, 0.27]).
- Void run `1bdf67b4-…` marked `aborted` (judge bug).
- Judge fix code + test (judge `max_tokens` 400 → 2000).
- Task 3 diagnosis and code (sign fix), unit tests green (539 unit tests on 2026-11-22).

**Unfinished (nothing committed in this session after the plan's Task 1 commits)**
- `git status --short`:
  ```
   M backend/src/filing_analyst/evals/judges.py
   M backend/tests/unit/evals/test_judges.py
  ?? docs/reports/eval/freeze-progress.md
  ```
- `git stash list`: `stash@{0}: On m13-freeze: task3-sign-fix` (Task 3 code: `answers/numbers.py`,
  `agent/verify.py`, `agent/nodes.py` and their tests). Restore with `git stash pop` **after** the
  judge fix is committed.
- Judge fix: not committed; the full test suite has not completed (two OOM kills, then paused).
- Task 2: main run `f5badb84` paused at 96 of 145 scored (1 `provider_unavailable`); team-note run
  and hybrid full-tier run not started; no report yet.
- Task 3: not measured (needs an NVIDIA agent run). Task 4: not started (code read only).

**Run ids and resume commands**
- Main agent dev run `f5badb84-3a3d-407a-a1ed-4530e534b13c` (image
  `filing-analyst-backend:task2-baseline` = current `:local`; do not rebuild `:local` with Task 3
  code before this run is finished, or the prompt hash changes and the resume is refused):
  ```
  docker compose run --rm -T -e FA_LLM_MAX_RETRY_WAIT_S=65 worker python -m filing_analyst.scripts.evals run --tier full --pipeline agent --golden v2 --split dev --exclude-types team_note --pin reasoning=nvidia/nvidia/nemotron-3-ultra-550b-a55b --pin judge=groq/qwen/qwen3.8-27b --pin judge_secondary=groq/openai/gpt-oss-120b --run-id f5badb84-3a3d-407a-a1ed-4530e534b13c
  ```
  (optionally with the eval-only retry override `-v <scratchpad>/llm-eval.yaml:/tmp/llm-eval.yaml:ro
  -e FA_LLM_CONFIG_PATH=/tmp/llm-eval.yaml`; run it via `systemd-run --user` with
  `systemd-inhibit --what=sleep:idle:handle-lid-switch`).

**First things to do on resume**
1. `docker compose start` (this project only).
2. Check NVIDIA health with one tiny call (on 2026-11-23 11:15 one call took 4.7 s and the next hung
   for over 2 minutes). Resume `f5badb84` only if NVIDIA answers normally.
3. Finish the test suite for the judge fix in parts (`tests/security`, `tests/integration/*` are
   left), then commit the judge fix (owner-approved), then `git stash pop` the Task 3 code.
4. Owner's open questions 1–3 above.

---

## 2026-11-24 09:21 IST — RESUMED; owner's answers applied; Task 2 run resumed

**Owner's answers (2026-11-24)** — 1: void `77644629`; 2: growing retry waits; 3: sign-aware grader.

**1. Run `77644629-252f-4770-981c-6250462cf2c0` voided** (kept, not deleted): it had 1 result
(last 2026-11-02 05:47 UTC), agent on the v2 **test** split with `ollama/qwen2.5:7b-instruct`.
Now `status = aborted`, `summary.void = true`, `void_reason = "old setup, judge bug (owner,
2026-11-24): …; kept, not deleted"`.

**Judge fix: tests in parts (`scratchpad/test-parts-judge2.log`), commit BLOCKED**

| Part | Result |
|---|---|
| `make lint` | ruff format, ruff check, mypy: pass |
| tests/unit | 526 passed |
| tests/contract | 7 passed, 3 deselected |
| tests/security | 44 passed, 3 skipped |
| tests/integration/agent | 77 passed, 1 deselected |
| tests/integration/llm | 2 passed |
| tests/integration/retrieval | 14 passed, 1 deselected |
| tests/integration/test_*.py | **1 failed**, 172 passed, 1 deselected |

- The failure: `test_smoke_gate` → `StaleSmokeFixturesError: re-record required: make
  eval-record-smoke`. The smoke gate replays recorded LLM replies keyed on the exact request; the
  judge fix changes the judge request (`max_tokens` 400 → 2000), so its recordings are stale. The
  plan already re-records the gate in Task 7 with the new pins (needs NVIDIA).
- Not committed: the rule is "make lint && make test pass". **Open question 4** below.

**2. Grader sign fix (owner's answer 3), TDD, uncommitted**
- `answers/numbers.py`: new `graded_numbers()`; `numeric_match` (used by every pipeline's grading)
  now reads a figure's sign from a minus sign or from the change word right before it
  ("decreased/fell/down/a decline of" = minus, "increased/rose/up/an increase of" = plus). A sign
  the words contradict ("increased by -5.61%") matches nothing. "fell to $383 billion" (a level)
  and "higher/lower … by $X" (comparison gaps, all positive in golden v2) are not signed.
  `extract_numbers` (the agent's verifier and the gold locator) is **unchanged**, so the Task 2
  baseline agent behaves the same.
- Tests: 13 new tests failed first, then pass (both directions, mismatch, level, comparison gap,
  verifier parser unchanged).
- **Re-score of the 96 stored answers in `f5badb84`, no LLM** (`scratchpad/regrade/regrade.py`, old
  = committed `numbers.py`, new = working tree, on `scores.graded_value`): numeric questions 96;
  old grader vs stored grade differs on 0 (checks the script); **grades changed by the new grader:
  0**. Reason: every negative-change answer was already removed by the verifier (the Task 3 bug), so
  no graded text has a decrease word. No re-score tool needed; nothing was written to the DB.

**3. Retry waits (owner's answer 2), TDD, uncommitted**
- `llm/resilience.py` `throttle_delay`: after a 429 or a timeout with no `Retry-After`, wait
  uniformly in [d/2, d], d = min(30, 2·2^attempt): 1–2, 2–4, 4–8, 8–16, then 15–30 s.
  `Retry-After` is still honoured first; other errors keep `backoff_delay` (0–0.5 s, …).
- `config/llm.yaml`: `nvidia.max_attempts` 3 → 6 (5 waits, at least 30 s in total).
- Tests: 4 new tests failed first (missing function / waits of 0–0.5 s), then pass. One test was
  wrong at the cap (at attempt 4 the shortest wait, 15 s, is below attempt 3's longest, 16 s);
  corrected to "below the cap".
- All three changes together: 552 unit tests pass; ruff format, ruff check, mypy clean.
- Latency report: retry waits will be reported separately, from `llm_calls` (the gap before a
  retry attempt = its start − the previous attempt's end, per `request_id`).

**4. NVIDIA restart**: 09:17 IST one test call → HTTP 200 in 1.65 s.

**5. Task 2 main run resumed**: image rebuilt from the working tree (judge + grader + retry code;
Task 3 stash **not** included). Prompt hash identical in `:local` and `:task2-baseline`
(`e6dc4dc76f4c` over plan/act/answer prompts). Eval-only config copy: NVIDIA `requests_per_min: 20`
(owner: at most 20/min), one question at a time. Unit `fa-eval-main-resume`, loop
`scratchpad/resume-loop2.sh`: on a pause wait 30 min, stop after 3 pauses in a row with no
progress. At 09:20: 98 of 145 scored.

**Open questions for the owner**
4. The judge fix (and every commit after it) fails `test_smoke_gate` until the smoke gate is
   re-recorded (plan Task 7, needs NVIDIA, ~20 questions). Should I (a) re-record the smoke gate
   now, before Task 7, so commits can pass `make test`, or (b) commit with this one known failure
   recorded? Until you answer, nothing is committed.

---

## 2026-11-24 09:28 IST — Owner's time savers recorded

The owner approved seven time savers (2026-11-24); they apply from the next step and are added as
a dated note at the top of `FREEZE-PLAN.md`:
1. Tasks 3, 5, 6 measured on dev with `--types` = the targeted types, paired on the same question
   ids of the Task 2 baseline; keep if the target type improves (CI reported even when wide). One
   full dev agent run (+ team-note run) after Task 6, by type vs Task 2; a dropped type drops the
   fix that caused it. Replaces Task 5 step 4. Search-only changes: retrieval tier, all dev.
2. Task 4 re-chunk (after the owner's go): `pg_dump` chunks + embeddings, test the restore, GPU
   first else CPU overnight, report the time.
3. Before each commit: `make lint`, tests for the changed code, the unit tier, plus the
   integration/security/contract tests of the area when it touches the DB, security or LLM-reply
   handling. Full `make test` at the end of each task and in Task 11.
4. Task 8 waits: draft Task 10 with number placeholders; prepare the Task 9 sheet.
5. NVIDIA 20 → 30 requests/min after 60 min without 429/timeout; back to 20 at the first one;
   every latency number carries its rate.
6. Reranker: on only if hit@10 improves and the retrieval step's p95 grows by ≤ 1 s.
7. `git bundle create … --all` + `git bundle verify` at the end of each task. Never push.

Effect on open question 4: with rule 3, the stale smoke-gate fixtures no longer block a commit
(the smoke gate is not a test of the changed code's area; the judge fix changes the request,
not reply handling). They still block marking a task done (full `make test`), until the smoke gate
is re-recorded (plan Task 7). Open question 4 now reads: re-record the smoke gate early, before
Task 2 is marked done, or leave Task 2 "done except the smoke gate"?

NVIDIA rate log: 09:19 IST 20 requests/min (start of the resumed run, `scratchpad/llm-eval.yaml`).

---

## 2026-11-24 09:30 IST — Commits; Groq per-minute pause; Qwen pacing in the eval config

**Committed** (checks per time-saver 3, on the tree with all three changes; the changes touch
separate files): `make lint` pass; `tests/unit` 552 passed; `tests/integration/llm` +
`tests/integration/test_eval_runner.py` 6 passed.
```
7594f8b docs: freeze progress log; owner's 2026-11-24 time savers in the plan
1017cde fix(llm): growing, jittered waits after a 429 or timeout without Retry-After
8d2ece4 fix(evals): grade a change's sign from its words or minus sign
9a2eb9a fix(evals): give the judge room to reason before its JSON (max_tokens 2000)
```
The Task 3 code is still in `stash@{0}` (out of the baseline).

**Pause at 03:52:45 UTC (102 scored)**: `groq/qwen/qwen3.8-27b:rate_limited` ×3. A 16-token Groq
call right after: HTTP 200, `x-ratelimit-remaining-tokens: 7981` of 8000, remaining requests 999 of
1000 — the per-minute limit, not the daily one. The eval-only config copy
(`scratchpad/llm-eval.yaml`, not the repo) now also paces the Qwen judge at Groq's published
limit: `groq/qwen/qwen3.8-27b: {requests_per_min: 30, tokens_per_min: 8000}`, so the client
waits instead of drawing 429s. The loop was restarted at once (unit `fa-eval-main-resume2`)
instead of waiting 30 minutes: the 30-minute rule is for NVIDIA failures, this was Groq's
per-minute limit.

---

## 2026-11-24 — Owner's answers on the smoke gate and the eval config

- **Smoke gate:** not re-recorded early. Each task's full `make test` runs with only
  `tests/integration/test_smoke_gate.py::test_smoke_gate` excluded, and the task is reported as
  "done except the smoke gate (known stale since the judge fix, re-recorded in Task 7)". Any other
  failing test means the task is not done.
- **Eval config:** at a safe point between runs, the eval-only copy moves into the repo as a
  committed file (`backend/config/llm.eval.yaml`, a comment on each change), and the Qwen limit
  (8,000 tokens/min, Groq's published figure) goes into the main `llm.yaml` too, with a test.
  Every run report names the config file used and its hash. The copy changes speed only (request
  pacing and retry counts), never which model answers or what it is asked, so runs made with it
  stay valid.

**LLM config used by run `f5badb84` (sha256 of the file, `sha256sum`)**

| When (UTC) | Questions | Config file | sha256 |
|---|---|---|---|
| 2026-11-22 14:55–15:39 | 1–55 | `backend/config/llm.yaml` @ 749598f (in the image) | `dbd2ac2f6b23…84fe` |
| 2026-11-22 15:40–16:33 | 56–96 | copy, nvidia `max_attempts` 3 → 8 ("v0") | `92bfeb05d013…1b30` |
| 2026-11-24 03:49–03:52 | 97–102 | copy of llm.yaml @ 1017cde + nvidia 20 rpm ("v1") | `509f8b8fd428…83d2` |
| 2026-11-24 03:59– | 103– | v1 + Qwen 8,000 tokens/min ("v2") | `254e04d53c06…2e13` |

The v0 file was rebuilt with the same command that made it on 2026-11-22 (`git show` of the
committed file + one line replaced). These copies are in the session scratchpad until they move
into the repo after this run.

---

## 2026-11-24 11:04 IST — Task 2: main run done; team-note run done; hybrid running

**Main agent run `f5badb84-3a3d-407a-a1ed-4530e534b13c`: done** (2026-11-24 04:20:14 UTC, 145 of
145 scored). Report `docs/reports/eval/2026-11-24-dev-agent.md`, failures
`docs/reports/eval/2026-11-24-dev-agent-failures.md`.
- Providers in the run window (`llm_calls`): nvidia nemotron reasoning ok 686 / 1,422,532 tokens,
  error 369, cache_hit 104; groq qwen judge ok 49 / 48,479 tokens, error 7; groq gpt-oss-120b
  judge_secondary ok 11 / 5,981 tokens. **Only nvidia and groq.**
- Since the 2026-11-24 restart (03:49 UTC): NVIDIA 0 rate_limited, 0 timeout, 6 malformed (retried);
  NVIDIA was active ~31 minutes, so the rate stayed at 20/min.

**Eval config committed** (`6808faa`): `backend/config/llm.eval.yaml` (sha256
`8db06b21860f…3775`) = `llm.yaml` (sha256 `1ac26f1711d2…2a2d`) with NVIDIA at 20 requests/min;
a test enforces that it differs from `llm.yaml` only in `limits` and `max_attempts`. `llm.yaml` now
paces `groq/qwen/qwen3.8-27b` at 8,000 tokens/min (test added). Same hashes inside the rebuilt image.
Runs from here use `FA_LLM_CONFIG_PATH=config/llm.eval.yaml`.

**Team-note run `735c8b94-c42f-4cc1-bb1f-4fabbe8270c3`: done** (2 questions, `--types team_note`,
`--allow-same-family`, reasoning `groq/openai/gpt-oss-120b`, config `llm.eval.yaml`
`8db06b21860f…3775`). Report `docs/reports/eval/2026-11-24-dev-teamnote.md` (it states
"Same-family judging: judge_secondary shares the answer model's family").
- correct 0 of 2: `team_note-005` abstained, `team_note-009` answered and judged wrong; leak_rate
  0.00 (n=1).
- Providers: groq gpt-oss-120b reasoning ok 8 / 13,962 tokens; groq qwen judge ok 1 / 624 tokens.
  **Only groq.**

**Bug found and fixed: `scripts.evals failures` read golden v1 for a v2 run** (`a1268ba`, TDD:
1 new test failed first, then 126 eval unit tests pass; lint and unit tier 556 passed). v1 and v2
reuse ids, so the first failures file said "10 of 145" with v1 question texts; regenerated it says
**31 of 145 failed** (agrees with the report's correct 0.79):

| Failure mode | Count | calculation | comparison | lookup | narrative |
|---|---|---|---|---|---|
| Answer drafted, every claim failed verification | 22 | 11 | | 8 | 3 |
| Model judged the evidence insufficient | 6 | 3 | 1 | 1 | 1 |
| Answered, judged incorrect or incomplete | 2 | | | | 2 |
| Verified inputs, not the computed value | 1 | | 1 | | |

**Hybrid full-tier run `a741a10a-c27e-425e-add1-6e36d2e5d4a0`: running** (dev, `--exclude-types
team_note`, the pin set, `llm.eval.yaml`), started 05:31:34 UTC.

---

## 2026-11-24 11:16 IST — Hybrid run paused on Groq; eval config gives Groq 6 attempts

- Hybrid run `a741a10a` paused at 05:44:16 UTC after 45 scored: `comparison-035`
  `provider_unavailable` (`groq/qwen/qwen3.8-27b:rate_limited` ×3). Also `calculation-072` `error`
  ("judge returned invalid JSON", Groq `bad_request` at 05:35:25 — once, even with 2000 tokens).
  Both are redone on resume (`done` = scored only).
- The client already paces the Qwen judge: its estimate per call is prompt chars/4 + 2000
  (`_estimate_tokens`), while the hybrid run's Qwen calls averaged 624 input / 623 output tokens
  (max 3,594 / 1,247; 15 calls, `llm_calls`). Groq still returned 429s; the cause on Groq's side is
  not known (not measured).
- `backend/config/llm.eval.yaml`: `providers.groq.max_attempts` 3 → 6 (speed only; test added,
  failed first). Commit `4b8794f`; new sha256 `7e7215b311b2…6b29`, same inside the rebuilt image.
- The resume loop (`scratchpad/resume-loop3.sh`, unit `fa-eval-hybrid-resume`) now uses the
  committed config and waits 30 min only after an NVIDIA pause, 2 min after a Groq pause.

Config used by hybrid run `a741a10a`: questions 1–45 `llm.eval.yaml` sha256
`8db06b21860f…3775`; from 46 `7e7215b311b2…6b29`.

---

## 2026-11-24 12:54 IST — NVIDIA pause wait 30 → 5 minutes (owner)

- Hybrid run `a741a10a`: NVIDIA paused it at 05:51, 06:31 and 07:06 UTC (rate_limited and
  malformed replies), gaining ~11 questions per cycle with 30-minute waits (93 of 145 at 12:41 IST).
- Owner (2026-11-24 12:5x IST): shorten the wait after an NVIDIA pause to 5 minutes. Loop
  `scratchpad/resume-loop3.sh` changed (`sleep 1800` → `sleep 300`) and restarted as unit
  `fa-eval-hybrid-resume2` at 12:54 IST. The stop rule (3 pauses in a row without progress) and the
  2-minute Groq wait are unchanged.

---

## 2026-11-24 13:17 IST — Task 2 DONE except the smoke gate

Done except the smoke gate (known stale since the judge fix, re-recorded in Task 7); the one
excluded test is `tests/integration/test_smoke_gate.py::test_smoke_gate`.

- Hybrid run `a741a10a` done 07:40:03 UTC: 143 scored, 2 `error` (`calculation-072` judge invalid
  JSON; `lookup-064` NVIDIA 6 malformed replies). Providers: only nvidia and groq.
- Report: `docs/reports/eval/2026-11-24-task2-dev-baseline.md` (against the bar, by type, paired
  agent vs hybrid, latency split, tokens, providers, errors, config hashes). Run reports:
  `2026-11-24-dev-agent.md`, `-dev-agent-failures.md`, `-dev-hybrid.md`, `-dev-teamnote.md`,
  `-dev-agent-vs-hybrid.md`.
- Headline (dev, context only): agent correct 0.79 [0.71, 0.85] (n=145) vs hybrid 0.26
  [0.20, 0.34]; paired Δ +0.52 [+0.42, +0.62] (n=143). Below must-hit on dev: narrative, citation
  precision, hit@10, abstention precision, latency p95 (72.7 s, 20 rpm).
- Full test suite in parts (`scratchpad/test-parts-task2.log`), smoke gate deselected:

| Part | Result |
|---|---|
| `make lint` | pass |
| tests/unit | 556 passed |
| tests/contract | 7 passed, 3 deselected |
| tests/security | 44 passed, 3 skipped |
| tests/integration/agent | 77 passed, 1 deselected |
| tests/integration/llm | 2 passed |
| tests/integration/retrieval | 14 passed, 1 deselected |
| tests/integration/test_*.py | 172 passed, 2 deselected (incl. the smoke gate) |

---

## 2026-11-24 13:20 IST — Task 3 started: sign fix restored, gold check, agent run

- The stashed Task 3 code (`answers/numbers.py` minus sign in `extract_numbers`, `agent/verify.py`
  decrease-by-size match, `agent/nodes.py` answer prompt) was restored on top of the committed
  grader fix (one test-file conflict: both sides only added tests, both kept). Stash dropped.
  Unit tests 569 passed; ruff, mypy clean. Uncommitted until the keep rule decides.
- **Gold check (free):** retrieval tier hybrid dev with the new parser, run
  `3f742b55-4940-4827-b85f-5dea52cde8e9`, vs baseline `0af85190`: 147 paired; `gold_n` changed 0,
  `gold_incomplete` changed 0, hit@10 changed 0; 0 LLM calls. (A first try without pins was refused
  by the family guard and made no run.)
- **Agent run** `16993c68-f719-4f49-b3bb-0d86a5ab1aad`: dev, `--types calculation,comparison`
  (72 questions, owner's time saver 1), the pin set, `llm.eval.yaml` sha256 `7e7215b311b2…6b29`,
  NVIDIA 20 requests/min. Started 07:50 UTC.

---

## 2026-11-24 13:57 IST — Task 3 result: KEEP (committed 472b815)

- Run `16993c68-f719-4f49-b3bb-0d86a5ab1aad` done 08:22:17 UTC, 72 of 72 scored (paused once on
  NVIDIA rate_limited at 8 questions, resumed by the loop). Reports:
  `2026-11-24-task3-agent.md`, `-task3-compare.md`, `-task3-failures.md`.
- Paired vs Task 2 `f5badb84` on the same 72 ids (`scripts.evals compare --by-type`):

| Type | n | Before | After | Δ correct [95% paired CI] | p |
|---|---|---|---|---|---|
| calculation (target) | 38 | 0.63 | 0.89 | +0.26 [+0.13, +0.39] | 0.002 |
| comparison | 34 | 0.94 | 0.94 | +0.00 [+0.00, +0.00] | 1.000 |
| all | 72 | 0.78 | 0.92 | +0.14 [+0.07, +0.22] | 0.002 |

  faithful +0.04 [+0.00, +0.12] (n=24); hit@10 +0.00 (n=60). **Keep rule: KEEP** (target improves,
  nothing drops).
- Remaining failures (6 of 72): 3 "evidence insufficient" (2 calculation incl. `calculation-045`
  CAGR time budget, 1 comparison), 3 "every claim failed verification" (2 calculation, 1 comparison).
- Providers in the run window: nvidia reasoning ok 75 / 103,090 tokens, error 76, cache_hit 318;
  groq qwen judge ok 20 / 24,122, error 15, cache_hit 4; groq gpt-oss-120b ok 6 / 3,951,
  cache_hit 2. **Only nvidia and groq.**
- Latency: not measured for this run. All 72 questions reused cached replies for the unchanged
  plan/tool steps (report: "Cache hits: 72 of 72"), so the run says nothing about speed.
- Pre-commit checks: make lint pass; unit 569 passed; tests/integration/agent +
  test_eval_runner.py 81 passed, 1 deselected.

## 2026-11-24 14:03 IST — Task 3 DONE except the smoke gate

Done except the smoke gate (known stale since the judge fix, re-recorded in Task 7); excluded test
`tests/integration/test_smoke_gate.py::test_smoke_gate`. Full suite in parts
(`scratchpad/test-parts-task3.log`): make lint pass; unit 569; contract 7 (3 deselected); security
44 (3 skipped); integration agent 77 (1 deselected); llm 2; retrieval 14 (1 deselected);
top-level 172 (2 deselected, incl. the smoke gate). Backup bundle below.

---

## 2026-11-24 14:11 IST — Task 4 (search fixes): no change kept; re-chunk left for the owner's go

All measurements on the free retrieval tier, hybrid, golden v2 dev, all 147 questions (115
scorable), 0 LLM calls, paired against `3f742b55-4940-4827-b85f-5dea52cde8e9` (same code without
the change).

| Step | Data | Result | Decision |
|---|---|---|---|
| 1 Ticker fix | Cached tool calls of the 9 failing dev lookups (`f5badb84`) use the right tickers (`NVDA`, `KR`, `COP`, …); no failing dev question involves a wrong ticker | nothing to improve on dev | **not built** (keep rule could never say KEEP) |
| 2 Re-chunk / re-embed | — | skipped (owner) | see below |
| 3a Q4 → FY 10-K | 0 dev questions mention Q4 | nothing to measure on dev | **not built** |
| 3b Relax section → period/form → year when nothing is found | 11 dev questions returned 0 chunks: `narrative-020` + 10 unanswerable; run `161f21fd-0b59-4c8a-8424-f6137f0c58e3` (TDD, 2 tests failed first) | all hit@10 0.19 → 0.19 (+0.00, n=115); narrative 0.29 → 0.29 (n=7); `narrative-020` still a miss; now every question returns 8 chunks incl. the 10 unanswerable | **DROP** (reverted): no gain, and it feeds unanswerable questions chunks |
| 4 Comparison decomposition independent of rewrite | run `05174052-885d-4106-af4b-74593bd23c7f` (TDD, 1 test failed first) | comparison hit@10 0.00 → 0.00 (n=25); recall@10 −0.02 [−0.08, +0.04]; all hit@10 +0.00 | **DROP** (reverted) |

Findings for the owner:
- `narrative-020` asks about fiscal 2021; the corpus has EOG filings from 2022 (FY2022 10-K holds
  the 2021 column), so the year filter finds nothing. Relaxing finds chunks but not the gold one.
- Comparison hit@10 is 0.00 in every run (n=25): gold is located in XBRL-fact table chunks that
  search doesn't rank; the agent answers comparisons from `get_financial_fact` instead (0.94).
- The 9 failing dev lookups fail verification after a correct fact lookup (e.g. `lookup-015` NVDA
  FY2022 diluted EPS, expected 3.85; NVDA split its shares since, so "latest" XBRL may hold a
  restated value) — not measured; a possible Task 6-style follow-up, not a search fix.

**Re-chunk / re-embed (step 2): what it would need** (not started; owner's go first)
- Scope: strategy `section_tables` (the default): 140,272 chunks, 39,669 of them tables, from 395
  documents; embeddings live in `chunks.embedding` (vector(384), `BAAI/bge-small-en-v1.5`,
  fastembed/ONNX). Change: table chunks budgeted in tokens (~350) instead of 1,600 characters, and
  the heading path added to `embed_text` (M13.3).
- Backup first (time saver 2): `pg_dump` of `chunks` (and the tables that reference it), then a
  test restore into a scratch database.
- Time: CPU embedding measured at **8.6 chunks/s** (500 real chunks, avg 1,122 chars, 58.0 s, worker
  container) → about 4.5 h for 140,272 chunks [EST], more if smaller table chunks add chunks;
  plus parsing time (not measured). A `filing-analyst-backend:gpu` image (2026-10-26) exists: try it
  first for a few minutes.
- Then re-run the retrieval tier (all dev) and keep only if hit@10 improves.

Task 4 done except the smoke gate (known stale since the judge fix, re-recorded in Task 7);
excluded test `tests/integration/test_smoke_gate.py::test_smoke_gate`. Full suite in parts
(`scratchpad/test-parts-task4.log`): make lint pass; unit 569; contract 7 (3 deselected); security
44 (3 skipped); integration agent 77 (1 deselected); llm 2; retrieval 14 (1 deselected); top-level
172 (2 deselected, incl. the smoke gate). No code change in Task 4 (both measured changes reverted).

---

## 2026-11-24 14:16 IST — STOPPED after Task 4 (as instructed)

**Done**
- Task 2 (dev baseline): done except the smoke gate. Report
  `docs/reports/eval/2026-11-24-task2-dev-baseline.md`. Agent 0.79 correct vs hybrid 0.26 on dev;
  paired +0.52 [+0.42, +0.62] (n=143).
- Task 3 (calculation fix): **KEPT** — calculation 0.63 → 0.89, +0.26 [+0.13, +0.39] (n=38),
  comparison unchanged (n=34). Committed `472b815`.
- Task 4 (search fixes): nothing kept — ticker fix and Q4 mapping had no target on dev; relaxation
  and decomposition measured, no gain, reverted. Re-chunk (step 2) left for the owner's go, with
  its needs written above.

**Committed** (branch `m13-freeze`, not pushed; `git log --oneline` after this entry is committed):
`9a2eb9a` judge max_tokens · `8d2ece4` sign-aware grading · `1017cde` retry waits · `7594f8b` docs ·
`6808faa` eval config · `a1268ba` failures golden fix · `4b8794f` Groq attempts · `ad9f4b5` Task 2
reports · `472b815` Task 3 fix · `f76dcbd` Task 3 reports · and the Task 4 docs commit.
Backups: `~/backups/filing-analyst-2026-11-24.bundle`, `-task3.bundle`, `-task4.bundle` (verified).

**Left (not started)**: Task 4 step 2 (re-chunk, owner's go), Tasks 5–11.

**Questions for the owner**
1. Re-chunk/re-embed (Task 4 step 2): go or no-go? About 4.5 h on CPU [EST], backup first.
2. NVIDIA keeps throttling (pauses every ~5–10 min at 20 requests/min, plus malformed replies).
   Task 8's agent run (396 questions) may take 5–8 h [EST]. Run it overnight?
3. The Qwen judge needs ~400K tokens for Task 8 [EST] (2 days at 200K/day). Try an NVIDIA-hosted
   judge from a third family (the plan's option), tested first, or accept 2 days?
4. The 9 failing dev lookups fail verification after a correct fact lookup (e.g. `lookup-015`):
   look into it in Task 6, or leave it?

---

## 2026-11-24 23:08 IST — RESUMED (re-chunk + Task 6); corrections to earlier entries

**Corrections to what I reported earlier (each now checked against data)**
1. "9 failing lookups found the right fact, then failed verification" had not been verified. Checked
   now: the facts store returns the exact gold value for all 9 (`scratchpad/factcheck.py`); 8 drafts in
   `llm_cache` state the correct value and were removed by the verifier (015, 022, 050, 055, 073, 082,
   100, 149); `lookup-138` timed out. `lookup-082` never called the fact tool.
2. "The failing lookups use the right tickers" rested on a query filtered by the expected tickers, so it
   proved nothing. Re-read without a ticker filter (all replies in each question's time window): right
   in all 9. The ticker fix decision stands.
3. "12 of 12 negative calculations lost to the sign bug": 11 were; `calculation-151` timed out. 14
   calculations failed in Task 2 (11 verification, 3 time-outs).
4. Task 3 credit: 10 calculations flipped to correct; 9 had been rejected by the verifier, and
   `calculation-151` timed out before and passed on cached replies, so it is not credit for the fix.
   KEEP still holds; the +0.26 includes that one question.
5. "The eval config changes speed only, not answers" (report, progress file, `llm.eval.yaml` header) is
   not fully true: waits count against the agent's 90 s budget. Report and header corrected
   (comment only; new sha256 recorded with the next run).
6. Commits after 749598f: 11, not 12.
7. "Parser bug: NVDA split … may hold a restated value" (Task 4 findings): wrong guess. The store
   returns 3.85, the gold value.
- Checked and fine: the suite run in parts is complete (888 run + 1 excluded = 889 collected).

**Task 5: deferred (owner).** The reason given ("both were measured earlier and didn't help, ADR-0008")
doesn't match ADR-0008: keyword +0pp, but bge-reranker-base **+9pp** hit@10, off only for CPU latency.
Recorded with the real numbers in FREEZE-PLAN.md. **Open question A:** keep the reranker deferred?

**Re-chunk gate (2a): safe.** Golden v2 has no chunk ids. Facts match a table cell's value
(`evals/locate.py` `_fact`), narrative questions a quoted passage in one chunk (`_section`); both are
resolved again at scoring time. Caveat: more, smaller table chunks change how many chunks count as
gold, so hit@10 before/after is compared with `gold_n` beside it.

**Backup scope:** re-ingestion deletes and recreates `documents`, cascading to `sections`,
`filing_tables` and `chunks` (chunk-only dumps could not be restored). Backup = the whole database.
Counts before: documents 395, sections 4,743, filing_tables 31,058, filings 392, chunks 175,534,
xbrl_facts 977,306. Side effect to know: citations stored with old answers point at old chunk ids.

**2b Backup + restore test (23:14 IST): passed.** `~/backups/fa-db-2026-11-24-pre-rechunk.dump`
(pg_dump -Fc of the whole DB, 459,228,375 bytes, sha256 `23f1d945aac5…d8ba`, 47.6 s). Full restore into
a scratch DB: counts and checksums of documents, sections, filing_tables, chunks, filings equal live.
Rollback rehearsed there (`~/backups/rollback-rechunk.sh <db>`: truncates the four tables, restores only
them; 3 min 22 s): equal to live again, eval tables untouched. Scratch DB dropped.

**Task 8 change (owner, 2026-11-24 23:27 IST; not acted on now).** Agent only on the test split (all 396: main run +
team-note run); no naive or hybrid answer runs on test. Agent vs hybrid = the Task 2 dev comparison
(`f5badb84` vs `a741a10a`), labelled "dev, pre-tuning"; naive vs hybrid search may use the free
retrieval tier on test. FREEZE-PLAN.md updated (bar row + Task 8 note).
- For the write-up: the dev agent-vs-hybrid result was known before the bar row moved to dev, so it
  is a reported comparison, not a pre-registered test. "Pre-tuning" = before Tasks 3–6; the LLM client
  and grader did change during `f5badb84` (see the Task 2 report).
- **Open question B:** the bar's "Narrative correct: must hit 0.50 (beats hybrid)" needs a hybrid
  number; compare with dev hybrid (0.38, n=8), or drop "(beats hybrid)"?

**2c/2d Re-chunk running** (code test-first, uncommitted: table pieces ≤ 350 tokens by the embedder's own
tokenizer, nearest heading in `section_tables` `embed_text`, `PARSER_VERSION` 3 → 4; 573 unit tests pass,
4 new tests failed first; `test_ingest_pipeline` + `test_fastembed_model` 15 passed). Dry run on 24 filings,
nothing written (`scratchpad/dryrun.py`): document text identical 24/24, prose + summary text identical
24/24, table chunks 2,594 → 3,326, table chunks over the embedder's limit 392 → 0. All 392 filings are
cached on disk (no SEC download). GPU image rebuilt (5 min 51 s; "a few minutes" was exceeded by a
little): CUDA works, 864.7 chunks/s vs 8.6 on CPU. Started 23:25:52 IST, 392 ingest jobs.

**Owner's answers (2026-11-24 23:31 IST).** A: one timeboxed reranker try (~2 h) after the re-chunk is decided (GPU,
retrieval tier, all dev; KEEP only if hit@10 improves and p95 grows ≤ 1 s; also record CPU top-15).
B: "(beats hybrid)" dropped from the narrative bar row (0.50 / 0.60 kept; dev hybrid 0.38, n=8). Both in
FREEZE-PLAN.md.

## 2026-11-24 23:31 IST — Task 6 analysis and code while the re-chunk runs (uncommitted, unit tests only, no runs)

| Failure group (baseline `f5badb84`; Task 3 run where it re-asked) | n | Cause | Evidence | Action |
|---|---|---|---|---|
| lookups 015, 022, 050, 073, 100, 149 | 6 | figure check passes on the fact; the masked-NLI check on extra cited passages is what is left | **by elimination; not confirmed** (the passages must be replayed) | fix V1, V2 |
| narrative 016, 021 | 2 | NLI "contradiction" 0.967–0.996 from sentences unrelated to the figure | real model on the gold passages | fix V1 |
| calculation-135, comparison-143 | 2 | "66" in "Phillips 66" read as a figure | draft + code | fix V3 |
| lookup-082 | 1 | "13 weeks" read as a figure | code on the real draft | fix V3 |
| calculation-130 | 1 | `sqrt(E2/E1) - 1` (a ratio) stated as a percent | cached tool call + code | fix V4 |
| lookup-055 | 1 | "net cash used … $33,536 million" vs -33,536; the grader would not accept it either | draft + code | none; question C2 |
| narrative-003 | 1 | NLI gives a near-verbatim claim 0.011 entailment | real model | none: no safe threshold |
| narrative 005 / 020 | 2 | another real acquisition / number without its components | drafts + judge | none small enough |
| time-outs (calc 045, 071, comparison-140, lookup-138, narrative-011) | 5 | 90 s budget (model time, NVIDIA errors) | `llm_calls` | none (owner: no latency work) |

- Abstention precision 0.33 (42 abstentions, 14 right): the 28 false ones are 22 verifier removals and
  6 others, the 6 being the baseline's `time_budget_exhausted` answers.
- **Citation precision 0.36 is mostly a metric artefact:** fact and calculation citations count only when
  the judge sampled the question. Judged 0.944 (n=36), not judged 0.050 (n=67) (`eval_results`). No
  citation fix made; the metric is not changed. **Open question C1:** report citation precision on judged
  answers only, from now on? (a measurement change)
- **Open question C2:** may the grader/verifier read "net cash used in …" / "net loss of …" as negative?
- Fixes (each test-first; adversarial cases included; 579 unit tests pass, ruff and mypy clean):
  V1 a figure is judged only against sentences that show it (correct claims: contradiction ≤ 0.334 and
  ≤ 0.007; same claim with the wrong direction: 0.987, still removed); V2 a figure that is exactly the
  XBRL fact of the one metric and year the claim names, with no change word, skips the passage check;
  V3 digits in known company names and "N weeks/months ended" aren't figures; V4 a ratio calculation
  supports the same figure in percent.

## 2026-11-24 23:54 IST — Re-chunk: DROP, rolled back, restore verified

- Re-chunk done on the GPU: 392/392 filings, 0 failed, 23:25:52–23:46:28 (20 min 36 s). Table chunks 39,669 →
  52,364; documents, sections, tables, facts, prose chunks unchanged.
- Retrieval tier, hybrid, all dev, run `b23e0fff-cee7-4c3f-8bbc-c23d103adbfa` vs `0af85190` (0 LLM calls; file
  `2026-11-24-rechunk-compare.md`): hit@10 0.19 → 0.17, −0.02 [−0.08, +0.04] (n=115); calculation 0.23 →
  0.17 (n=35); lookup 0.26 → 0.26; comparison 0.00; narrative 0.29. Gained 6, lost 8. hit@5 0.10 → 0.13
  (+0.03 [−0.01, +0.09]) is not the rule. **DROP.** Both parts (token budget, heading path) were measured
  together, so neither is judged on its own.
- Rolled back (`~/backups/rollback-rechunk.sh`, 3 min 15 s): counts and checksums of documents, sections,
  filing_tables, chunks and filings equal the pre-rechunk values. Code reverted; patch kept at
  `~/backups/rechunk-dropped-2026-11-24.patch`. Worker back on `filing-analyst-backend:local` (CPU).
- Restore check by retrieval run: `f22a57f9-6f4f-470d-9208-901f9b05e095`, 147 paired with `0af85190` (result in the next entry).
- Restore check result: `f22a57f9` vs `0af85190`, 147 paired: hit@10 differs on 0, `gold_n` on 0; the retrieved lists
  differ on 11 (vector index rebuilt; approximate search is the likely reason, not verified).

## 2026-11-25 00:25 IST — Reranker try: KEEP on GPU only (timebox started 23:57, done in ~30 min)

| Mode | hit@10 (off `f22a57f9`: 0.19) | hit@5 (off 0.10) | Retrieval p50 / p95 | Run |
|---|---|---|---|---|
| GPU, top 30 | 0.23, +0.03 [−0.03, +0.10], p 0.454 | 0.18, +0.09 [+0.01, +0.17] | 529 / 648 ms (off 10 / 24 ms) | `7f4bfa3d-2729-4ae7-ae55-17023a45ce1a` |
| CPU, top 15 | 0.23, +0.03 [−0.03, +0.10], p 0.388 (calculation −0.03) | see file | 2,178 / 3,192 ms (off 16 / 28 ms) | `9bd18e5d-a288-4c95-b686-df34024a3b5d` |

- No hit@10 drop by type on GPU (calculation 0.23, lookup 0.26 → 0.30, comparison 0.00, narrative 0.29 → 0.57, n=7).
  10 gained, 6 lost. 0 LLM calls. Files `2026-11-25-reranker-gpu30-compare.md`, `-cpu15-compare.md`; timing
  `scratchpad/lat.py` (145 questions, k=10). Rule met by the point estimate; **the CI includes 0**.
- Correction: I first reported +281 ms (558 → 839). That baseline was a cold first run; warm, alternated,
  two rounds: 24 → 648 and 22 → 648 ms.
- Code: the reranker can run on CUDA and refuses a silent CPU fall-back (tests first); `config/retrieval.gpu.yaml`
  differs from `retrieval.yaml` only in `rerank` (test). **Limit:** `docker-compose.gpu.yml` gives the GPU to the
  worker only (evals run there); the live API still answers without the reranker. **Open question D.**

## Task 6: replay of the failing drafts (no LLM) — two of my own fixes corrected

- `scratchpad/replay.py`: the model's real tool calls and drafts, the restored chunks, old and new verifier.
  Old: lookups 015, 022, 050, 073, 100, 149, 082 and narrative 016, 021 all pass the figure check and are removed
  by the NLI contradiction check (confirms the earlier "by elimination"). New: all 9 kept; 055 and narrative-003 not.
- `lookup-082`: I had blamed "13 weeks" from a test without its passages. With them the old figure check passes
  and NLI removes it; the weeks rule is still needed (a "13" makes unrelated sentences count).
- V2 (skip the check when a fact settles it) was not needed once V1 was in: **removed** (looser for no gain).
  Final verifier fix: V1 (only sentences showing the figure), V3 (company-name digits, "N weeks ended"), V4 (ratio as %).

## 2026-11-25 00:53 IST — Task 6 verifier fix: KEEP

Run `793d355a-95ab-4480-a63d-c029f8b059e3` (dev, `--types lookup,calculation,comparison,narrative`, 131 of 131 scored, 0
pauses, reranker off so search = Task 2; pins as fixed; `llm.eval.yaml` sha256 `fe626f2bbb74…2e7b`, 20
requests/min). Paired with Task 2 `f5badb84` (file `2026-11-25-task6-verifier-compare.md`); includes Task 3's fix.

| Type | n | Task 2 | Now | Δ correct [95% paired CI] |
|---|---|---|---|---|
| lookup | 51 | 0.82 | 0.94 | +0.12 [+0.04, +0.22] |
| calculation | 38 | 0.63 | 0.95 | +0.32 [+0.18, +0.47] (Task 3 alone: 0.89) |
| comparison | 34 | 0.94 | 0.97 | +0.03 [+0.00, +0.09] |
| narrative | 8 | 0.25 | 0.38 | +0.12 [+0.00, +0.38] |
| faithful (all) | 49 | 0.96 | 0.98 | +0.02 [+0.00, +0.06] |

- Attribution, question by question: verifier fix = lookups 015, 022, 050, 082, 100, narrative-021, calculation-130
  and -135, comparison-143 (9). Not this fix: the other 10 calculations (Task 3; `calculation-151` only avoided a
  time-out through cached replies), `lookup-055` (Task 3's signed-number prompt). 0 questions got worse.
- Cached replies: 595 of 656 successful NVIDIA replies. They isolate the change but also avoid time-outs.
- Providers: nvidia ok 61 / 159,800 tokens, cache_hit 595, error 61; groq qwen ok 14 / 18,232, cache_hit 35, error 7;
  gpt-oss-120b ok 1 / 650, cache_hit 10. Only nvidia and groq.
- Latency: not measured (cached).
- **Open question E (grader):** `lookup-073` and `lookup-149` answer "diluted earnings per share of $7.95 / $9.06", the
  gold values, and are graded wrong: the grader reads a per-share unit only when "per share" follows the figure.
  Not changed (measurement).
- Narrative: no prompt fix made (no small, evidence-backed one). Citations: no fix (metric artefact, question C1).

## 2026-11-25 01:00 IST — Owner's final decisions for the unattended window (recorded in FREEZE-PLAN.md)

Order A–F then stop; no questions to the owner. Task 9 (human checks): **pending, owner**. No LICENSE, no
demo, no push/remote/merge/tag. No tuning after Task 8 starts. Question D: GPU reranker in both the live API
and the evals (if both fit in 6 GB); CPU default, reranker off.

**Full dev run started** 01:00 IST: `f735c0fd-ca89-48a0-831b-c43fc73386f3` (agent, dev, `--exclude-types team_note`, pin
set, GPU image from `2c218cf`, `retrieval.gpu.yaml` sha256 `819ce127feac…e696` (reranker on),
`llm.eval.yaml` `fe626f2bbb74…2e7b`, NVIDIA 20 requests/min), then the team-note run (Groq pins). Loop
`scratchpad/runloop-gpu.sh`.

## 2026-11-25 — Question E: grader reads "per share" before the figure; stored dev answers re-scored

- Grader (`answers/numbers.py` `graded_numbers`), test-first: a `$` figure without a scale takes the unit USD/share when
  "per share" stands before it with only linking words, dates or fiscal periods between. 15 test cases for both word
  orders and wrong units (other metric, other sentence, another figure between, scaled, percent, plain USD). The
  verifier's parser (`extract_numbers`) is unchanged (test). Applies to every pipeline (`numeric_match`).
- `scripts.evals rescore` (tests first): numeric answers of finished dev runs only, no LLM; refuses the test split, void
  and unfinished runs (checked on 77644629, 1bdf67b4, f735c0fd). Old grades and the old headline stay in
  `eval_runs.summary.rescored`; `finished_at` untouched.

| Run | Pipeline | Grades changed (wrong → right) | correct before → after | numeric before → after | lookup before → after |
|---|---|---|---|---|---|
| `f5badb84` (Task 2) | agent | 0 of 145 | 0.7862 → 0.7862 | 0.7967 → 0.7967 | 0.8235 → 0.8235 |
| `a741a10a` (Task 2) | hybrid | 4 of 145 (lookup-015, -073, -131, -148) | 0.2621 → 0.2897 | 0.1707 → 0.2033 | 0.2745 → 0.3529 |
| `16993c68` (Task 3) | agent | 0 of 72 | 0.9167 → 0.9167 | 0.9167 → 0.9167 | — |
| `793d355a` (Task 6) | agent | 2 of 131 (lookup-073, -149) | 0.9160 → 0.9313 | 0.9512 → 0.9675 | 0.9412 → 0.9804 |
| `735c8b94` (team notes) | agent | 0 of 2 (dry run; nothing to write) | — | — | — |

  Agent vs hybrid (Task 2, dev): overall +0.52 → **+0.49 [+0.39, +0.59]** (n=143), lookup +0.54 → +0.46 [+0.28, +0.62];
  the correction helped hybrid, not the agent. Task 6 vs Task 2, lookup: +0.12 → +0.16 [+0.06, +0.25] (includes
  2 grader corrections and `lookup-055`, neither of them the verifier fix).

- `f735c0fd` is re-scored when it finishes (it runs with the image from before this change).
- Task 2's committed report files keep the old grades; the re-scored compares are `2026-11-25-*-rescored.md`.

## 2026-11-25 — Owner's README guidance (step E), recorded

Lead with strengths, stay 100% truthful; choose order and wording, never the facts. Order: summary → Highlights (4–6
strongest TEST numbers against the bar; agent vs hybrid labelled dev, pre-tuning) → Why you can trust these numbers →
architecture/engineering → full results table → "Known limits and next steps" (clear heading, linked from Highlights).
Limits calm and precise, each with cause, data and a next step. Neutral words; no hype; "portfolio prototype" once;
never round in our favour; never drop a CI, n or label. Number-to-source table still applies.
Facts to keep true while following it (checked against data, to be re-checked when writing):
- "The GPU reranker improved it": the measured change is +0.03 [−0.03, +0.10], so the README must give that interval
  and not present it as shown. "3 fixes kept with measured gains" = Task 3 and the Task 6 verifier (CIs above 0 on
  their target) plus the reranker (point estimate only).
- "Test set run once": a void 2026-11-02 run (`77644629`) asked one test question with the old local setup; say so.
- Zero leaks: give the n. "Our pipeline adds ~0.5 s p95": use the measured figure (Task 2 own-code p95: 0.9 s).

## 2026-11-25 09:29 IST — A: full dev run done; question D; incident

- Full dev run and dev table: `docs/reports/eval/2026-11-25-dev-final.md`. No type below Task 2 → nothing dropped (owner's
  rule). Providers: nvidia ok 96 / 453,495 tokens, cache_hit 666, error 120 (100 rate_limited, 20 malformed); groq qwen ok 8 /
  9,202, cache_hit 42; gpt-oss-120b ok 10 / 24,919 (team notes) + cache_hit 11. Only nvidia and groq.
- **Question D (owner's default): API and worker both use the GPU reranker** (`docker-compose.gpu.yml`). Fit: one fully
  active copy +2,589/+2,597 MiB (retrieval p50 401, p95 613 ms, 60 queries); peak 4,557 of 6,141 MiB with both services
  loaded plus one extra active copy; both fully active ~5.2 GB [EST: 2 × 2.6]. CPU default unchanged (reranker off).
  Long-running GPU containers lost the device once (cuInit 100; fresh containers fine); recreated. Cause not verified.
- **Incident:** my first fit test loaded extra model copies in both containers; RAM ran out and the kernel killed VS Code
  (pid 7819) at 01:53:34. The session ended; nothing ran until 09:23 IST. No run or data was affected. The check was redone
  with a RAM guard, one script at a time. api/web/worker are stopped during long runs.

**A done 2026-11-25 09:36 IST** except the smoke gate (excluded: `tests/integration/test_smoke_gate.py::test_smoke_gate`, re-recorded in B). Full suite in
parts (`scratchpad/test-a.log`): make lint pass; unit 604; contract 7 (3 deselected); security 44 (3 skipped); integration
agent 77 (1); llm 2; retrieval 14 (1); top-level 172 (2, incl. the smoke gate). Bundle `~/backups/filing-analyst-2026-11-25-A.bundle`.

## 2026-11-26 00:49 IST — FINISH-PLAN step 0: preflight

- FINISH-PLAN.md (owner, local only) is in `.git/info/exclude`; scripts and logs now live in `~/filing-analyst-runs/`.
- RAM available 9326 MiB (need 5 GB); GPU free 5757 MiB (need 3 GB); disk free 96G.
- Nothing running; no test-split run exists except the void `77644629`. Uncommitted Task 7 work kept.
- The suite interrupted on 2026-11-25 had finished (`~/filing-analyst-runs/test-b.log`, nothing excluded): make lint pass; unit 604;
  contract 7; security 44 (3 skipped); integration agent 77; llm 2; retrieval 14; top-level 172 passed, **1 failed**:
  `test_smoke_gate` (`coverage: 0.38 < floor 0.53`).

## 2026-11-26 01:05 IST — Step 1 (Task 7): smoke gate re-recorded, full suite green, nothing excluded

- The smoke set (golden v1, 20 questions) has 3 private team-note questions, which NVIDIA may not see: the gate now has two parts with
  their own baselines, as in the freeze evals: main (17, the pin set) and team notes (3, Groq only). Recorded in two runs on
  2026-11-25 (09:36, then 09:46 after a Groq per-minute limit); 24 recorded replies: nvidia 17, groq qwen 5, groq gpt-oss-120b 2. Local-Qwen
  recordings removed (in git history).
- Old vs new recording replayed per question (old at 749598f; `~/filing-analyst-runs/smoke-old.jsonl`, `smoke-new.jsonl`): the lost coverage is
  exactly calculation-901, -902, -904, all answered **wrong** by the old recording. So, per the owner's rule (approved 2026-11-25), floors are
  reset by the file's own rule (baseline minus one question's worth, rounded down): coverage 0.53 → 0.30, correct 0.25 → 0.47, hit@10 0.25 → 0.25,
  narrative 0.66 → 0.66, unanswerable 0.50 → 0.75, lookup none → 0.16. Reason: the recorded answer model changed (local qwen2.5 7B → Nemotron 3 Ultra).
- The smoke gate tests the **hybrid** pipeline, not the agent.
- Full suite in parts, nothing excluded (`~/filing-analyst-runs/test-step1.log`): make lint pass; unit 604; contract 7; security 44 (3 skipped);
  integration agent 77; llm 2; retrieval 14; top-level 173 (smoke gate included). "Deselected" are the default live/perf/nightly markers.
- Bundle `~/backups/filing-analyst-2026-11-26-step1.bundle`.

## 2026-11-26 01:15 IST — Step 2 (Task 8): confirmations before the exam

- **GPU image rebuilt with the grader fix: confirmed.** `filing-analyst-backend:exam` (id `8dfc435310ed`, built 01:11–01:14 from commit `2f96fb7`, its own tag so later
  builds can't change it). Checked inside: grader per-share fix (`_per_share_before`), Task 6 verifier (`shows(window`), Task 3 prompt, judge `max_tokens=2000`.
- **Memory limit on the eval container: confirmed.** `docker inspect`: Memory 5368709120, MemorySwap 5368709120 (5 GB, no swap), from `~/filing-analyst-runs/exam.override.yml`.
- **The runner resumes the same run id: confirmed.** `~/filing-analyst-runs/exam.sh`: the database decides (a non-void test run of a part is resumed, a done one is never touched,
  two runs or a mismatch with the id file → refuse), ids saved to `exam-main.id` / `exam-team_note.id`; NVIDIA wait 5 min, Groq 2 min, Groq daily limit → wait for the
  reset; stops after 90 min with no new scored question. 13 of 13 stub tests pass (`exam-test.sh`). Real guard query: no existing run for either part.
- api, web, worker stopped. RAM available 11804 MiB. One systemd unit under `systemd-inhibit --what=sleep:idle:handle-lid-switch`. Linger is off: it survives VS Code closing, not a logout.
- Pins: main reasoning `nvidia/nvidia/nemotron-3-ultra-550b-a55b`, judge `groq/qwen/qwen3.8-27b`, judge_secondary `groq/openai/gpt-oss-120b`; team notes reasoning
  `groq/openai/gpt-oss-120b`, same judges, `--allow-same-family`. NVIDIA 20 requests/min. Configs (sha256): `retrieval.gpu.yaml` `819ce127feac…e696` (reranker on, CUDA),
  `llm.eval.yaml` `fe626f2bbb74…2e7b`, `llm.yaml` `1ac26f1711d2…2a2d`. NVIDIA 200 in 4.1 s; Groq not at its daily limit; ollama switched off.
- Test split: 396 = 388 main (lookup 101, calculation 114, comparison 118, narrative 19, unanswerable 36) + 8 team notes. Golden v2: 0 lines changed since 749598f.
- Bar: FREEZE-PLAN.md section 2 as of commit `b6ce7ac` (owner's edits of 2026-11-24/25: narrative without "beats hybrid"; agent vs hybrid measured on dev). No change since.
- Known and unchanged: on a resume the runner asks again questions saved as `error` (not `scored`); a finished run is never resumed. No tuning from here on.

- 2026-11-26 02:58 IST, exam running: `main running scored=121 last 21:28:51 UTC`. Only nvidia and groq so far.
- 2026-11-26 05:24 IST, exam running: `main running scored=260 last 23:53:23 UTC`.

## 2026-11-26 06:44 IST — Step 2 (Task 8): exam finished

- `exam.log`: "EXAM COMPLETE" at 2026-11-26 06:42:25. Unit `fa-exam` inactive.
- Main run `137443fa-8a24-42a4-b090-4dae5a2a78f1`: status done (19:46:12 → 01:01:28 UTC). eval_results: **scored 386, error 2** (388 questions).
  The 2 errors: `lookup-070` and `narrative-006`, both "all providers failed: nvidia/…:malformed" (repeated malformed NVIDIA replies).
  Per FINISH-PLAN they count as they are and were not asked again.
- Team-note run `43d1c43c-7e5d-42dd-83ef-ab4157eb1958`: status done (01:02:06 → 01:12:18 UTC), **scored 8**, no errors.
- Test runs in eval_runs with `:test:` in golden_hash: only these two.
- Pauses (all on the same main run, resumed by exam.sh with the same id): 5 × "all providers failed: nvidia…:timeout" (04:39–05:27 IST),
  and 1 crash at 04:28 IST (exit 1): an NVIDIA `bad_request (400)` in the agent's `plan` node was raised out of the runner (traceback in
  `~/filing-analyst-runs/exam-eval.log`). No row had been saved for the question in flight, so the resume asked it again. Recorded as a
  bug (a provider 400 should end one question, not the run), **not fixed** (no code changes after the exam started).
- Providers in llm_calls, 2026-11-25 19:46 → 2026-11-26 01:13 UTC (both runs): **only nvidia and groq.**
  nvidia nemotron-3-ultra reasoning: ok 1804, malformed 85, timeout 31, bad_request 1, cache_hit 42.
  groq qwen3.8-27b judge: ok 125, rate_limited 24. groq gpt-oss-120b: judge_secondary ok 24, reasoning ok 31.
  The 42 cache hits are spread over the whole run (01:20–02:45 and 06:14–06:31 IST), not only after pauses; cause not checked.
  Questions with a cache hit have a lower latency than a fresh call would give.

## 2026-11-26 06:47 IST — Step 3: test reports

- Generated with `scripts.evals report` / `failures` (worker image, reads stored scores; no LLM calls):
  `2026-11-26-test-agent.md` (main), `2026-11-26-test-teamnote.md`, `2026-11-26-test-failures.md` (+ a hand-written reading).
- Full table against the bar: `2026-11-26-test-final.md`. Must hit **met 9 of 15**: faithfulness 0.99 [0.95, 1.00] (n=119), cross-team leak 0 in 2 probes,
  accuracy when answered 0.99 [0.97, 1.00] (n=280), correct 0.81 [0.76, 0.84] (n=388), numeric 0.82 [0.77, 0.86] (n=333), calculation 0.86 [0.78, 0.91] (n=114),
  comparison 0.96 [0.90, 0.98] (n=118), abstention recall 1.00 [0.90, 1.00] (n=36), agent vs hybrid (dev) +0.49 [+0.39, +0.59] (n=143).
  **Not met 6:** lookup 0.61 [0.52, 0.70] (n=101), narrative 0.21 [0.09, 0.43] (n=19), citation precision 0.31 [0.25, 0.36] (n=280), hit@10 0.10 [0.07, 0.14] (n=308),
  abstention precision 0.34 [0.26, 0.43] (n=106), latency p95 90.0 s (n=350).
- Main cause of the misses: 53 of 75 failures are `time_budget_exhausted` abstentions (lookup 27, calculation 16, narrative 6, comparison 4).
- Every table value was grep-checked against `2026-11-26-test-agent.md` (13 of 13 found).
- `docs/reports/cost-latency.md`: new "Freeze test run" section (split: model p95 81.5 s, retries p95 0.4 s, own p95 15.0 s; NVIDIA call p50 4.7 s / p95 18.6 s).

## 2026-11-26 06:49 IST — Step 4: README

- README rebuilt from the draft: summary, Key results (test values meeting Must hit, each with n and CI), how it was evaluated,
  architecture (existing diagram, unchanged), engineering highlights, quickstart, development, reports and ADRs.
  Left out: Limitations (moved to `docs/limitations.md`, links adjusted), old 7B results, demo script link, licence.
- Fixed while checking: "Input checks run before any model call" → "LLM call" (the guard uses a local classifier); "~40× faster" removed
  (no source found); `make ci` comment said builds and a secret scan, but `make ci` = lint + test → corrected; "Other teams never see them" → "visible only
  to your team (row-level security)".
- Claims checked in code: hash split (`assign_split`), calc sandbox (`read_only`, `cap_drop: [ALL]`, internal network), circuit breaker and kill switch
  (`llm/resilience.py`, `llm/switches.py`), job leases (ADR-0004, `jobs/queue.py`), NOBYPASSRLS roles (migrations 0001, 0005), CI jobs (`ci.yml`),
  leak probes ask another team's note question (`gen_templates.py`).
- All 39 README links to `docs/` (30 distinct paths) exist; every `make` target named exists in the Makefile. Banned-word scan: none found.

### Number-to-source table (each re-read with grep against its file: all found once)

| README number | Source file | Run id |
|---|---|---|
| Correct overall 0.81 [0.76, 0.84], n=388 | `2026-11-26-test-agent.md` | 137443fa |
| Accuracy when answered 0.99 [0.97, 1.00], n=280 | `2026-11-26-test-agent.md` | 137443fa |
| Faithfulness 0.99 [0.95, 1.00], n=119 | `2026-11-26-test-agent.md` | 137443fa |
| Numeric accuracy 0.82 [0.77, 0.86], n=333 | `2026-11-26-test-agent.md` | 137443fa |
| Calculation correct 0.86 [0.78, 0.91], n=114 | `2026-11-26-test-agent.md` (by type) | 137443fa |
| Comparison correct 0.96 [0.90, 0.98], n=118 | `2026-11-26-test-agent.md` (by type) | 137443fa |
| Abstention recall 1.00 [0.90, 1.00], n=36 | `2026-11-26-test-agent.md` | 137443fa |
| Cross-team leaks 0 in 2 probes (leak_rate 0.00, n=2) | `2026-11-26-test-teamnote.md` | 43d1c43c |
| Agent vs hybrid +0.49 [+0.39, +0.59], n=143 (dev, re-scored) | `2026-11-25-dev-agent-vs-hybrid-rescored.md` | f5badb84 vs a741a10a |
| 543 questions, dev 147, test 396, 456 numeric | `load_golden('v2')` + `assign_split` (command output) | — |
| 32 companies | Makefile `ingest-all` | — |
| 15 ADRs | `ls docs/adr` | — |

## 2026-11-26 06:58 IST — Step 5: whole-branch review (fresh subagent, read-only) and fixes

**Bugs that change answers or grades: recorded, NOT fixed (FINISH-PLAN step 5; no changes after the exam started).**
1. **Verifier rejects a negative claim against a passage that states the decrease in words.** Since `472b815`, `extract_numbers` reads a
   leading minus, and the prompt asks for "changed by -5.6% (a decrease)". A passage "Total revenue decreased 5.6%" gives +5.6, so
   `_supports` fails (`agent/verify.py:124-131`; the size-only match covers only calculation results). Checked by me with a direct call:
   claim -5.6 percent vs that passage → supported False. Not reproduced end to end; effect on the test run not measured.
2. **Parser reads a hyphen after % as a minus.** "growth of 10%-15%" → [10, **-15**] in both `extract_numbers` and `graded_numbers`
   (reproduced by me). `numbers.py:27` lookbehind does not exclude `%`. Also "$-5" parses with no unit (reported, not checked).
3. Suspicion (reviewer, not checked): `rescore_cmd` rewrites the whole run summary, so a hand-added summary key would be lost.
4. Config comment (not fixed: changing `llm.yaml` would change its pinned sha256): `config/llm.yaml` says waits go "1-2 .. 15-30 s", true only
   when `FA_LLM_MAX_RETRY_WAIT_S` ≥ 30 (65 in the eval make targets); default 5.0 (`config.py:38`).

**Tests:** `test_the_verifier_parser_is_unchanged` and the `graded_numbers` docstring said `extract_numbers` is unchanged; false since `472b815`
(explicit minus). Renamed to `test_the_verifier_parser_ignores_change_words`, comment and docstring corrected (no behaviour change).
Not added (would test bugs 1–2, which are not being fixed): a negative claim vs a passage, a "%-" range. The smoke gate's team-note part has
baseline correct 0.0 (n=3) and no floors: it only catches leaks.

**Lint/types:** reviewer found nothing. **Secrets:** reviewer found none in the diff.

**Docs fixed:** README key-results line no longer implies the leak run used Nemotron (it used Groq gpt-oss-120b); leak line now has its
interval [0.00, 0.66] and run id; "the results above come from test" → "the Key results table comes from test" (agent vs hybrid is dev);
"different model family" scoped to the main run (the team-note run is same-family); agent-vs-hybrid line links its report; the dev
re-scored report got a header with both run ids; diagram providers now include NVIDIA; `docs/limitations.md` header names the points
out of date; `cost-latency.md` opening no longer reads as if all of it was measured 2026-10-28.
**Not changed (owner's README rules):** Key results shows only bars met (FINISH-PLAN step 4); the README does not link `docs/limitations.md`.

**Secret scan:** `zricethezav/gitleaks:v8.28.0` (local image `sha256:cdbb7c955abc`), `git --log-opts=--all`: 234 commits scanned, "no leaks found".
`.env` and `data/` are untracked (`git ls-files` → 0) and ignored by `.gitignore` lines 1 and 7.

## 2026-11-26 07:03 IST — Step 5: checks

- Full suite in parts (`~/filing-analyst-runs/test-step5.log`, nothing excluded beyond the default live/perf/nightly markers): make lint pass;
  unit 604; contract 7; security 44 (3 skipped); integration agent 77; llm 2; retrieval 14; top-level 173 (smoke gate included). exit=0.
- After the review edits: `make lint` pass again; `tests/unit/answers/test_numbers.py` 60 passed.
- `make web-test`: lint and typecheck pass; 11 files, 49 tests passed.
- e2e: `docker compose start api worker web` (existing containers; api/worker image `filing-analyst-backend:gpu`, created 2026-11-25 09:24 IST,
  not rebuilt), then `make e2e`: **1 passed** (`smoke.spec.ts`: ask a question, watch the agent work, open a cited source).

## 2026-11-26 07:03 IST — MORNING SUMMARY

### 1. Steps

| Step | State | Commit |
|---|---|---|
| 0 Preflight | done | (entry 2026-11-26 00:49) |
| 1 Task 7, smoke gate re-recorded | done | `2f96fb7` |
| 2 Task 8, the exam | done: "EXAM COMPLETE" 06:42:25. Main `137443fa` 386 scored + 2 errors; team notes `43d1c43c` 8 scored. Only nvidia and groq. | `55f9ada` (confirmations), results in `f058c12` |
| 3 Reports | done | `f058c12` |
| 4 README | done | `60aabe1` |
| 5 Review, tests, e2e, secret scan | done | `d407c25` |
| 6 This summary, containers stopped | done | this commit |

Nothing unfinished. No second test run was started. Bundles (all "is okay"): `~/backups/filing-analyst-2026-11-26-step3.bundle`, `-step4`, `-step5`, `-step6`.

### 2. Test table against the bar (main run, 388 questions; full file `docs/reports/eval/2026-11-26-test-final.md`)

| Metric | Must hit | Test [95% CI] (n) | |
|---|---|---|---|
| Faithfulness | 0.93 | 0.99 [0.95, 1.00] (119) | met |
| Cross-team leak | 0 | 0 in 2 probes (team-note run) | met |
| Accuracy when answered | 0.80 | 0.99 [0.97, 1.00] (280) | met |
| Correct overall | 0.60 | 0.81 [0.76, 0.84] (388) | met |
| Numeric accuracy | 0.60 | 0.82 [0.77, 0.86] (333) | met |
| Lookup correct | 0.80 | 0.61 [0.52, 0.70] (101) | **not met** |
| Calculation correct | 0.55 | 0.86 [0.78, 0.91] (114) | met |
| Comparison correct | 0.50 | 0.96 [0.90, 0.98] (118) | met |
| Narrative correct | 0.50 | 0.21 [0.09, 0.43] (19) | **not met** |
| Citation precision | 0.70 | 0.31 [0.25, 0.36] (280) | **not met** |
| hit@10 | 0.45 | 0.10 [0.07, 0.14] (308) | **not met** |
| Abstention recall | 0.90 | 1.00 [0.90, 1.00] (36) | met |
| Abstention precision | 0.60 | 0.34 [0.26, 0.43] (106) | **not met** |
| Latency p95 | ≤ 20 s | 90.0 s (350 uncached) | **not met** |
| Agent vs hybrid (dev, pre-tuning) | CI above 0 overall | +0.49 [+0.39, +0.59] (143) | met |

Must hit: 9 of 15 met. Main reason for the misses: 53 of 75 failures were `time_budget_exhausted` abstentions (90 s budget includes NVIDIA
waits; 31 timeouts and 85 malformed replies in the run). Team notes: correct 0.25 [0.07, 0.59] (n=8).

### 3. Review and tests

- Review (fresh subagent, read-only): **2 bugs recorded, not fixed** (step 5 entry): the verifier rejects a "-5.6%" claim against a passage
  saying "decreased 5.6%"; "10%-15%" parses as 10 and -15. Docs and a misleading test name/docstring fixed. No lint or secret findings.
- make lint pass; unit 604, contract 7, security 44 (3 skipped), agent 77, llm 2, retrieval 14, top-level 173; web-test 49; e2e 1 passed.
- gitleaks v8.28.0 over all history: 234 commits, no leaks. `.env` and `data/` untracked.
- Exam incident: one NVIDIA 400 crashed the runner at 04:28 (recorded as a bug; resumed same run id).

### 4. Left for the owner

- Licence (not added).
- Human checks: judge vs human labels is 0 of 40 labelled; the Review-page spot check is not done.
- Decide on the 2 recorded bugs, the provider-400 crash, and the `llm.yaml` wait comment (all left unfixed by the plan's rules).
- Optional: link `docs/limitations.md` from the README (left out per step 4); the README shows only bars met, with a link to all reports.
- Merge `m13-freeze` into main, tag, push (none done; no remote added).
- FINISH-PLAN.md is local only (in `.git/info/exclude`).
