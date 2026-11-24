# Freeze plan: fix, measure, publish

Written 2026-11-21, model setup updated 2026-11-22. This plan takes the project from "built" to
"frozen and on GitHub". No new features. Three quality fixes, one honest final measurement, then
packaging.

**How to use it:** one Claude session runs this plan **one task at a time**. After every task it
stops, reports (template at the end), and waits for the owner to say `next`.

> **Note (owner, 2026-11-24): time savers.** These apply from the next step on and override the
> task text below where they differ. The bar (section 2) and the honesty rules don't change.
> 1. **Fix measurement (Tasks 3, 5, 6):** measure each fix on dev with `--types` set to the types
>    it targets, paired against the **same question ids** in the Task 2 baseline. Keep a fix if
>    its target type improves; report the CI even when it is wide (small set). After Task 6, one
>    full dev agent run (all types except team_note, plus the team-note run), compared with
>    Task 2 by type; if a type dropped, find the fix that caused it and drop that fix. This
>    replaces Task 5 step 4. Search-only changes are still measured on the free retrieval tier
>    over all dev questions.
> 2. **Task 4 re-chunk/re-embed (owner's go first):** `pg_dump` the chunks and embeddings tables
>    and check that the restore command works; try the GPU for a few minutes, else run on CPU
>    overnight in the background; report the time taken.
> 3. **Before each commit:** `make lint`, the tests for the changed code, the unit tier, and the
>    integration/security/contract tests for that area when the change touches the database,
>    security or LLM-reply handling. The full `make test` (in parts if memory is tight) runs at
>    the end of each task, before it is marked done, and again in Task 11.
> 4. **During Task 8 grading waits:** draft Task 10 (README, changelog, licence; no demo) with a
>    placeholder for every number, filled only from the final report files; prepare the Task 9
>    hand-check sheet once the agent's test answers exist.
> 5. **NVIDIA speed:** start at 20 requests/min; after 60 minutes with no 429 or timeout, raise to
>    30/min; back to 20 at the first 429 or timeout. Record each change and note the rate beside
>    every latency number.
> 6. **Reranker (Task 5):** on only if hit@10 improves **and** it adds at most 1 s to the
>    retrieval step's p95. Replaces "p95 stays within the latency bar", which can't be met while
>    the answer model alone takes longer than 20 s.
> 7. **Backup:** at the end of each task, `git bundle create ~/backups/filing-analyst-<date>.bundle
>    --all` and `git bundle verify`. Never push.
>
> Unchanged: the test split runs once, on all 396 questions, with naive + hybrid + agent; paired
> stats with CIs; team notes go only to Groq; commit only tested work the keep rule keeps; every
> number comes from command output.

> **Note (owner, 2026-11-25): final unattended window.** Overrides the text below where it differs.
> Order: A finish Task 6 (verifier, question D, one full dev run + team notes, dev table, full tests,
> backup) → B Task 7 (smoke gate re-recorded, golden v1, pin set; then the full `make test` with **no**
> test excluded) → C Task 8 (**agent only**, test split, all 396: main + team-note run) → D Task 9
> **skipped, "pending, owner"** → E Task 10 (README + eval CHANGELOG; no demo, **no LICENSE file**) →
> F Task 11 **review only** → stop. Question D: GPU reranker in both the live API and the evals if they
> fit in 6 GB together; CPU stays the default with the reranker off.
> Never: push, remote, GitHub repo, merge into main, tag; change pins/models/providers/keys; local LLM;
> edit golden v2; a second test run (an interrupted Task 8 resumes the same run id); tuning after Task 8
> starts (docs, tests and lint only; answer-changing bugs go to "Known issues", unfixed).
> Limits: same error 3 times → record and go to the next independent step; 2 honest tries per fix; no
> new scored question for 90 min → stop the run, record the resume command; Groq daily limit → wait for
> the reset; Task 8 not fully scored 72 h after its start → stop. Bundles after A, C, E and F.

---

## 1. Ground rules (apply to every task)

### No local LLM
- Never start Ollama: no `make ollama-gpu`, no `--profile ollama`, no `docker compose up ollama`.
- Never pass an `ollama/...` pin. Never run `make eval-nli BUILD=1` (it builds with the local model).
- `make eval-followups` always gets `MODEL=nvidia/nvidia/nemotron-3-ultra-550b-a55b`.
- The small local helper models stay: bge-small (embeddings), the NLI DeBERTa (verifier), the
  injection DeBERTa (input guard), and the reranker if Task 5 turns it on. They are not LLMs.
- Ollama is switched off in `llm_provider_switches` (2026-11-21) and its container is stopped.

### The model setup (decided 2026-11-22, all free tiers, no paid plan)

| Role | Pin | Provider |
|---|---|---|
| Answer (`reasoning`) | `nvidia/nvidia/nemotron-3-ultra-550b-a55b` | NVIDIA build.nvidia.com, free, up to 40 requests/min |
| Main judge (`judge`) | `groq/qwen/qwen3.8-27b` | Groq free |
| Second judge (`judge_secondary`) | `groq/openai/gpt-oss-120b` | Groq free |

Every eval run passes exactly these three pins (the "pin set"):

```
--pin reasoning=nvidia/nvidia/nemotron-3-ultra-550b-a55b
--pin judge=groq/qwen/qwen3.8-27b
--pin judge_secondary=groq/openai/gpt-oss-120b
```

Why this setup (verified 2026-11-22 with small test calls):
- OpenAI key expired; Groq paid, Mistral free (paid models blocked, 0 req/min) and OpenRouter free
  (gpt-oss gone, key invalid) are not usable. `openai/gpt-oss-120b` on NVIDIA reached end of life
  on 2026-09-03 (HTTP 410).
- On NVIDIA, `nvidia/nemotron-3-ultra-550b-a55b` passed both checks the agent needs: a correct tool
  call (~3 s) and valid `json_schema` output (correct 6.41% margin, ~2.5 s).
  Backup: `nvidia/nemotron-3.5-super-vl-120b-a12b` (also passed both, faster).
  Rejected: `mistralai/mistral-large-4-1t-a52b` (empty JSON-schema output), `moonshotai/kimi-k3.1-pro`
  and `z-ai/glm-5.3-flash` (no reply within 90 s).
- Judges come from other families than the answer model (Qwen, OpenAI vs NVIDIA Nemotron).
  Gemini is dropped as a judge: its free Flash tier allows only ~20 requests/day.
- Only three pins exist (`evals/runner.py` `ROLES`). In an eval run the agent passes the reasoning
  pin to every agent call, so its `fast`-role calls (follow-up rewrite) also use Nemotron. A
  `--pin fast=...` is rejected.
- The smoke re-record uses the same three: `make eval-record-smoke SMOKE_PINS="reasoning=nvidia/nvidia/nemotron-3-ultra-550b-a55b,judge=groq/qwen/qwen3.8-27b,judge_secondary=groq/openai/gpt-oss-120b"`.
  The smoke gate stays on golden **v1** (`tests/integration/test_smoke_gate.py`), by decision.

Config this setup needs (Task 0 proposes it, the owner approves it):
- An `nvidia` provider in `backend/config/llm.yaml`: base URL `https://integrate.api.nvidia.com/v1`,
  `api_key_env: NVIDIA_API_KEY`, `json_schema: true`, a `timeout_s` (some NVIDIA models hang), and
  `reasoning_effort` only if a test call shows the model accepts it.
- A pin is accepted only if its provider is in that role's route list (`llm/client.py:140-147`), so:
  add the NVIDIA model to the `reasoning` (and `fast`) role lists, and add `groq/openai/gpt-oss-120b`
  to the `judge_secondary` list. The NVIDIA entry goes **last before ollama** in both lists, so the
  app's live fallback order is unchanged (decided 2026-11-22; eval runs use pins).
- The approved diff (Task 0) is applied in Task 1.
- `limits:` rows: NVIDIA ~40 requests/min (the account shows "up to 40 rpm"; use a little less);
  Groq rows stay at the free-tier numbers. `prices:` rows at 0 for the NVIDIA model (free), so
  as-if-paid cost reporting stays honest.
- `llm/families.py`: add a `("nemotron", "nvidia")` marker, so the family guard really checks the
  answer model instead of returning "unknown".

### Private data (team-note questions) — decided 2026-11-22
- Team-note questions are private data. The runner gives them a team principal (`ask_as_team`),
  so every agent call is `DataClass.PRIVATE`. Only providers with `allows_private: true` may see them.
- **`nvidia` is `allows_private: false`.** NVIDIA API Trial Terms of Service: §3 says NVIDIA collects
  "User Content and Generated Content to improve NVIDIA products and services, including AI models";
  §2 forbids "any confidential information".
- With `false`, a team-note question in a Nemotron run raises `NoAllowedProviderError` and the
  runner **stops the whole run**. So every run is split in two:
  - **Main run:** `--exclude-types team_note` with the pin set above.
  - **Team-note run (separate, labelled):** `--types team_note`, pinned
    `reasoning=groq/openai/gpt-oss-120b`, `judge=groq/qwen/qwen3.8-27b`,
    `judge_secondary=groq/openai/gpt-oss-120b`, with `--allow-same-family` (the second judge is
    the answerer's family). The report must say so; the main judge (Qwen) is a different family.
  - `--types` / `--exclude-types` don't exist yet: added in Task 1 (TDD).
- Team-note questions in golden v2: **2 in dev, 8 in test** (counted 2026-11-22).
- **Reporting:** headline metrics come from the main run and say "team notes excluded". Team-note
  results are reported as their own labelled part.
- Groq stays `allows_private: true`, so both judges can grade team notes.

### Every LLM call is pinned
- A pinned call has no fallback (`llm/client.py:147`). Before letting any long run continue, check
  its recorded pins (run header / report) match the pin set. If they don't, stop the run.
- Two calls are never pinned: the memory summary (`memory/context.py`) and the LLM query rewrite
  (`retrieval/rewrite.py`, off by default). Ollama is switched off, so they cannot fall back to it.
  `scripts.evals` reads that switch (`build_llm_client`), and the switch also filters pinned routes.
- `report`, `failures`, `compare` and `handcheck` call no LLM.

### Check the providers after every eval run
After every eval run, report the providers and models that run used, from `llm_calls`, grouped,
with call counts. Only `nvidia` and `groq` may appear. If anything else appears, stop and tell the
owner.

### Limit stop
- When a pinned model is blocked (daily quota, repeated 429s, or the NVIDIA trial ends), the run
  stops cleanly (`evals/runner.py:7`).
- The session then **stops and tells the owner**: which provider/model, the run id, tokens used so
  far, and the exact resume command (same command with `--run-id <id>`).
- It waits for the owner's go (for a daily quota: after the reset). It never switches model to keep
  going.

### Measuring honestly
- **Tune on `--split dev` only.** The `test` split is run **once**, in Task 8.
- Every change is compared with `scripts.evals compare --a <before> --b <after> --by-type`.
  Keep a change only if its target metric improves and nothing else drops (paired CI, ADR-0015).
- Search-only changes are measured first with `--tier retrieval` (no LLM, costs $0).
- Golden v2 and its dev/test split are frozen. Don't edit them.
- If something must change after the test run, it is reported as a second, labelled run. The first
  run is never replaced or hidden.

### Safety and hygiene
- One long job at a time. Long runs go through `systemd-run --user` and are kept awake with
  `systemd-inhibit --what=sleep:idle`. Watch RAM; if the laptop strains, stop and report.
- Code changes: test first (TDD), then implement. `make lint && make test` must pass before a commit.
  Use `&&`, never `;`, and `set -o pipefail` when piping test output.
- Commit only after the owner approves at a stop. Never push before Task 11.
- Never print `.env` values. Check keys by name only.

---

## 2. The bar (set 2026-11-21, frozen before the test run)

Measured on golden **v2, test split**, with the pin set. v1 numbers are not comparable; the
"today" column is context only (v1, local 7B, 2026-11-02). Bars are the owner's targets (estimates).

| Metric | Today (7B, v1) | Must hit | Impressive |
|---|---|---|---|
| Faithfulness | 0.88 | 0.93 | 0.97 |
| Cross-team leak | 0 | 0 | 0 |
| Accuracy when answered | 0.57 | 0.80 | 0.90 |
| Correct overall | 0.38 | 0.60 | 0.70 |
| Numeric accuracy | 0.28 | 0.60 | 0.75 |
| Lookup correct | 0.50 | 0.80 | 0.90 |
| Calculation correct | 0.11 | 0.55 | 0.70 |
| Comparison correct | 0.12 | 0.50 | 0.65 |
| Narrative correct (owner, 2026-11-24: "beats hybrid" dropped; dev hybrid was 0.38 on n=8, too small to compare) | 0.15 | 0.50 | 0.60 |
| Citation precision | 0.38 | 0.70 | 0.80 |
| hit@10 | 0.24 | 0.45 | 0.55 |
| Abstention recall | 0.93 | 0.90 | 0.95 |
| Abstention precision | 0.28 | 0.60 | 0.75 |
| Latency p95 | 90 s | ≤ 20 s | ≤ 12 s |
| Agent vs hybrid (paired), **measured on dev, pre-tuning** (owner, 2026-11-24) | — | CI above 0 overall | CI above 0 on every type |

A missed bar is reported with its reason. It is not a reason to re-run the test split.

---

## 3. Time and quota estimate (estimates)

- Agent ≈ 9,800 tokens and ~5 LLM calls per question; naive/hybrid ≈ 2,900 tokens, 1 call
  (`docs/reports/cost-latency.md`). v2 = 543 questions: dev 147, test 396 (counted 2026-11-22).
- **Answering (NVIDIA, free, up to 40 requests/min):** at most ~8 agent questions/min; plan on
  3–5/min. A dev agent run ≈ 40–60 min; the final run (naive + hybrid + agent on test) ≈ 2–3 h.
- **Judging (Groq free, 200K tokens/day per model, per the repo's notes):** numeric answers are
  graded by code, so only narrative, team-note and a 30% numeric sample go to the judge. The main
  judge's daily quota **may be the bottleneck** for the final run (possibly 2–3 days of judging).
  Task 2 measures judge tokens per question. If judging is the bottleneck, the session proposes an
  NVIDIA-hosted judge from a third family (for example `google/gemma-4-31b-it`), tested first, and
  the owner decides.
- **Cost: $0.** Everything runs on free tiers.

| Task | LLM use | Time (est.) |
|---|---|---|
| 2 Dev baseline | agent on dev, 1 run + judging | ~1 h + judge quota |
| 3, 5, 6 Fixes | ~3 agent dev runs (search fixes use the free retrieval tier) | ~3 h + judge quota |
| 7 Smoke re-record | 20 questions | minutes |
| 8 Final test run | naive + hybrid + agent on test | ~2–3 h + judge quota |

---

## 4. Tasks

### Task 0: Preflight (finish it)
Already done (2026-11-21): git state checked; Ollama stopped and switched off; key names checked;
`report`/`failures`/`compare`/`handcheck` confirmed LLM-free; the pin set's three-pin rule found.

Still to do:
1. Confirm `NVIDIA_API_KEY` exists in `.env` (name only). With one tiny call, check whether
   `nvidia/nemotron-3-ultra-550b-a55b` accepts `reasoning_effort`, and read any rate-limit headers.
2. Read NVIDIA's API trial terms and data-use policy. Quote the relevant lines and propose
   `allows_private` for the `nvidia` provider.
3. Propose (don't apply yet) the `llm.yaml` and `llm/families.py` changes listed in section 1
   ("Config this setup needs"). Show the diff.
4. Confirm `scripts.evals run` accepts the new pin set (a dry check, or `--max 1` on dev with the
   owner's OK) and that the family guard passes.
5. Run `make lint && make test` as a green baseline.

**Stop.** Report the findings, the proposed diff, and the `allows_private` proposal.

### Task 1: Close out M12
1. Apply and commit the approved `llm.yaml` / `families.py` changes (with a unit test for the new
   family marker), and the ADR-0006 addendum. Note the provider change in ADR-0003.
2. Add `--types` / `--exclude-types` (comma-separated question types) to `scripts.evals run`,
   test first (TDD). The filter is part of the run's identity, so a resume can't silently change it.
3. Update the milestone table in `docs/superpowers/plans/2026-10-23-roadmap.md` (M0–M7 and M9–M12 done; M8 partly done, its remaining items are Tasks 8–11).
4. Commit this plan file.
5. `make lint && make test && make web-test`.
6. With the owner's OK: merge `m12-eval-credibility` into `main`, then create branch `m13-freeze`
   from `main`.

**Stop.**

### Task 2: Dev baseline with the strong model
1. Retrieval tier on dev (free): `scripts.evals run --tier retrieval --golden v2 --split dev`.
2. Agent full tier on dev with the pin set and `--exclude-types team_note`. Check the pins in the
   run header straight away.
3. The team-note run on dev (`--types team_note`, Groq pins, `--allow-same-family`), as decided in
   section 1 (private data).
4. `scripts.evals report` and `scripts.evals failures` for the run. Measure judge tokens per
   question and say whether Groq's judge quota will bottleneck later runs.

**Stop.** Report the numbers against the bar, the top failure causes, tokens used, and both run ids
(these are the "before" for every later comparison).

### Task 3: Fix A — calculations and comparisons
Failure analysis: 38% of failures were drafts whose claims all failed verification (wrong
formulas), and 10% gave inputs without the computed value.
1. Ratio, margin, growth and change questions must go through the `calculate` tool. Add formula
   templates (for example operating margin = operating income / revenue).
2. The answer must state the computed final value; a comparison must name the leader.
3. Unit tests first; then the agent on dev with the pin set; then `compare` against Task 2, by type.

**Stop.** Keep or drop, with the paired numbers.

### Task 4: Fix B1 — known search bugs
1. Ticker fix: pass the planner's resolved ticker to the tool step (`lookup-001`: Meta searched as `FB`).
2. Table chunks budgeted in **tokens** (~350), not 1,600 characters (≈627 tokens, cut at the
   embedder's 512-token limit). Add the heading path to `embed_text` (M13.3). This needs a
   re-chunk/re-embed of the corpus: local embedder, no LLM. Report how long it takes.
3. Filters: Q4 maps to the FY 10-K; relax section → period → year instead of returning nothing (M13.2).
4. Comparison decomposition always on (one search per company, per-company quota), separate from
   the synonym rewrite, which stays off (M13.1).
5. Measure each change on `--tier retrieval --split dev` (free) and keep only the winners.

**Stop.**

### Task 5: Fix B2 — re-test the switched-off stages
> **Note (2026-11-24): deferred by the owner; not run in the freeze.** Earlier measurements
> (ADR-0008, golden v1, CPU): keyword search +0pp hit@10 (0.29 → 0.29, +298 ms); rerank MiniLM +2pp
> (+882 ms); **rerank bge-reranker-base +9pp** (0.29 [0.22, 0.38] → 0.38 [0.30, 0.48]) at p95 6.8 s on
> CPU, left off for latency, with "on the GPU worker it's likely affordable". So the reranker was
> not shown to be useless; the owner's message gave "both didn't help" as the reason, which ADR-0008
> doesn't say. Open question for the owner in `freeze-progress.md`.
> **Update (owner, 2026-11-24): one timeboxed reranker try** (max ~2 h), after the re-chunk is decided:
> bge-reranker-base on the GPU, retrieval tier, all dev. KEEP only if hit@10 improves **and** it adds
> at most 1 s to the retrieval step's p95. Also measure CPU top-15 and record it (what a no-GPU
> deployment would get). If it doesn't qualify: deferred, with the real numbers. BM25 stays deferred.
> **Result (2026-11-25): kept, GPU only.** hit@10 0.19 → 0.23 (+0.03 [−0.03, +0.10], not distinguishable from
> 0), p95 +624 ms. CPU top 15: 0.23 at +3.2 s, off. See ADR-0008's addendum.

1. Real BM25 keyword search (in-process `bm25s` over the prefiltered candidates) in place of
   `ts_rank_cd`, then retune RRF `fusion_k` (M13.4).
2. Reranker `BAAI/bge-reranker-base`: try the laptop GPU (onnxruntime-gpu), and on CPU top 15
   instead of 30 (M13.5). Record p95 latency.
3. Each one measured on the retrieval tier, dev. Turn on only if hit@10 improves and p95 stays
   within the latency bar.
4. One agent dev run with the pin set to confirm the end-to-end gain from Tasks 4–5.
5. Update ADR-0008 and `retrieval.yaml` comments with the new measurements.

**Stop.**

### Task 6: Fix C — narrative answers
Narrative scored 0.15 for the agent against 0.48 for hybrid.
1. From the latest dev failures, sort narrative failures into: declined despite evidence, judged
   incomplete, claims failed verification, no evidence.
2. Check whether the NLI verifier removes correct paraphrases (threshold 0.6, 2-sentence windows).
   Recalibrate with `make eval-nli` (never `BUILD=1`) if needed.
3. Make the smallest fix the evidence supports. Agent dev run, then `compare`.

**Stop.**

### Task 7: Re-record the CI smoke gate
Prompts changed, so the recorded fixtures and baseline are stale.
1. Re-record with the pin set (`make eval-record-smoke SMOKE_PINS=...`, see section 1). The gate
   stays on golden v1.
2. `make test` (smoke gate test included), lint, and a frontend test pass.

**Stop.**

### Task 8: The final run (test split, once)
> **Note (owner, 2026-11-24): agent only on test.** Replaces step 2 and the "naive + hybrid + agent"
> line in the 2026-11-24 time-savers note. Run the **agent only** on the test split (all 396: the main
> run plus the team-note run). No naive or hybrid answer runs on test. Agent vs hybrid is reported
> from the Task 2 dev runs (`f5badb84` vs `a741a10a`, before any tuning of the agent), labelled
> "dev, pre-tuning". Naive vs hybrid *search* may be shown with the free retrieval tier on test.
> Recorded with it: the dev result was already known (+0.52 [+0.42, +0.62]) when this row moved to
> dev, so the row is a report, not a test.

1. Confirm the bar in section 2 is unchanged. Record the commit sha being measured.
2. Run naive, hybrid and agent on `--golden v2 --split test` with the pin set and
   `--exclude-types team_note`, plus the labelled team-note run for each (section 1). Resume on
   limit stops.
3. Reports for all three; `compare` agent vs hybrid and hybrid vs naive, by type; failure analysis;
   update `docs/reports/cost-latency.md` with the measured latency and tokens.
4. A results table: every metric against Must hit / Impressive, with the 95% CI.

**Stop.** No tuning after this point.

### Task 9: Owner's human checks (owner's time ~1–2 h)
1. `scripts.evals handcheck --run-id <agent test run> --n 40`: the owner checks 40 numeric answers.
2. The owner labels 40 narrative and team-note answers on the Review page ("Judge calibration").
   Start the app with `make up` (no Ollama profile).
3. Regenerate the agent report so the judge-vs-human line shows real agreement.

**Stop.**

### Task 10: Packaging
1. README: v2 test results against the bar first; the old 7B row kept and labelled (v1, local);
   the model setup and why (free tiers, families); limitations updated; "Next steps" = remaining
   M13/M14 items.
2. Eval CHANGELOG entry (the v1 → v2 change, the model change, and Tasks 3–6).
3. LICENSE: the owner chooses (MIT suggested).
4. Architecture image for the README (the owner may export one from the explainer page).
5. Update `docs/demo-script.md`; the owner records a short demo video or GIF.

**Stop.**

### Task 11: Final review and publish
1. A whole-branch review by a fresh subagent; fix what it finds.
2. `make lint && make test && make web-test`, plus the e2e suite.
3. Secret scan of the full history (for example `gitleaks detect`). Confirm `.env` and `data/` are
   untracked.
4. Merge `m13-freeze` into `main` and tag `v1.0`.
5. The owner creates the GitHub repo (public or private: owner's choice) and gives the URL. Add the
   remote and push `main` and the tag. Only with the owner's explicit go.

**Done: project frozen.**

---

## 5. Report at every stop

```
Task N — <name>: done / blocked
Changed: <files, one line each>
Checks: <commands run and their result>
Numbers: <metric: before → after [95% CI]>, against the bar where relevant
Providers used (from llm_calls): <provider/model: calls>   (only nvidia and groq allowed)
Tokens used this task: <from llm_calls>   Running total: <n>
Run ids: <ids>
Decision needed: <what the owner must answer, or "none — say next">
```

---

## 6. Prompt to start (or resume) a session

```
Read FREEZE-PLAN.md in this repo root and follow it exactly. It is the only plan for this phase.
Rules that always apply: never use a local LLM (no Ollama, no ollama pins); every eval run uses the
pin set in section 1 (NVIDIA Nemotron 3 Ultra answers, Groq Qwen and Groq gpt-oss-120b judge);
if a pinned model is blocked by a quota or rate limit, stop and tell me the provider, run id,
tokens used and the resume command, then wait for my go; tune only on the dev split; run the
test split once (Task 8); never print .env values; commit only after I approve; never push before
Task 11. Use test-driven development for code changes and the paired compare for every change.
Work one task at a time. At the end of each task, give the report in section 5 and wait for me to
say "next". First, tell me which task is next (check git log and the reports for what is already
done), then start it.
```
