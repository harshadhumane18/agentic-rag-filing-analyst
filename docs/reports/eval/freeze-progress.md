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
