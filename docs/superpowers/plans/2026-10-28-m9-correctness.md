# M9: Correctness of answers and of measurement — implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** make every number the agent shows actually supported by evidence (metric, period, unit, direction, not just digits), and make every published eval number honest. Then re-baseline the reports and the README.

**Architecture:**
- The deterministic numeric verifier in `agent/verify.py` becomes **semantic**: it checks metric, period, unit, scale and direction.
- NLI moves off the event loop and gains a contradiction check.
- LLM outputs become schema-constrained Pydantic models, with one repair retry.
- The eval side changes in four ways:
  - grading uses a structured final value
  - the gold locator does rounding-aware cell matching per company
  - errors, coverage, cost and cache hits are reported honestly
  - re-ingestion changes the config hash

**Tech stack:** Python 3.12, Pydantic v2, onnxruntime, LangGraph, pytest, Postgres (testcontainers).

**Spec:** [2026-10-28-production-hardening-roadmap.md](2026-10-28-production-hardening-roadmap.md) §M9. Design background is in ADR-0006 (eval design) and ADR-0010 (NLI).

## Global Constraints

- $0: no paid APIs. Eval runs use local Ollama `qwen2.5:7b-instruct` for answers and Groq free tier for the judge, as in v1.
- PRIVATE data only goes to `allows_private` providers.
- **Never claim human evaluation.** Calibration labels are programmatic ("labels by construction") and are described that way.
- Old checkpoints must still load. New schema fields are optional with defaults.
- **Run every test command from `backend/` with `set -o pipefail`.** A piped command once hid a failing test.
- Commits end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Work on branch `m9-correctness`, stacked on `ui-redesign`. Nothing is merged to `main` without the owner's approval.
- `make verify` (ruff, mypy, pytest) stays green after every task.

## Review Focus

These are the five failures most likely to bite a real user that no single task's tests cover by construction. Each one is pinned by a test in the owning task.

1. **A correct claim that also mentions a filing form or quarter** ("per the 10-K", "in Q3") must stay verified. *(Task 1)*
2. **A claim that states the right number but the wrong metric or year** must be removed, even though the digits match. *(Task 2)*
3. **A comparison answer that only covered one company** must not score as a retrieval hit, and must not count as correct if it names the wrong leader. *(Tasks 7, 8)*
4. **A run whose LLM returns truncated or invalid JSON** must retry once and then abstain with a clear reason, not crash. *(Task 5)*
5. **A verify step over many long passages** must not block other requests on the event loop. *(Task 3)*

---

### Task 1: Claim number extraction ignores form and period tokens; facts carry metric and period

**Files:**
- Modify: `backend/src/filing_analyst/answers/schema.py` (`FactRefModel`)
- Modify: `backend/src/filing_analyst/agent/tools/facts.py`
- Modify: `backend/src/filing_analyst/agent/verify.py` (`_claim_numbers`)
- Test: `backend/tests/unit/agent/test_verify.py`, `backend/tests/unit/answers/test_schema.py`

**Interfaces:**
- **Produces:**
  - `FactRefModel` gains optional fields `metric: str | None = None`, `fiscal_year: int | None = None` and `fiscal_period: str | None = None`. `get_financial_fact` fills them from `FactArgs.metric` and `FactRef.fiscal_year` / `FactRef.fiscal_period`.
  - `claim_numbers(text: str) -> list[ParsedNumber]` (public) in `verify.py`.

- [ ] **Step 1: Write the failing tests**
  - `test_form_and_period_tokens_are_not_claim_numbers`:
    - `claim_numbers("Apple's 10-K reports Q3 FY2024 revenue of $391.0 billion (Item 7, Note 2).")` has exactly one number, `391.0e9 USD`.
    - `claim_numbers("In fiscal 2024 revenue grew")` returns `[]`.
  - `test_correct_claim_with_form_token_verified`: "Apple's 10-K reports FY2024 revenue of $391.0 billion." citing the revenue fact is verified.
  - `test_old_fact_ref_without_metric_loads`: `FactRefModel.model_validate` on a dict without the new keys works.
- [ ] **Step 2: Run them and confirm they fail.** Run `uv run pytest tests/unit/agent/test_verify.py tests/unit/answers/test_schema.py -q`. The first two fail: "10" and "3" are extracted.
- [ ] **Step 3: Implement.**
  - Before calling `extract_numbers`, `claim_numbers` blanks out these tokens:
    `_FORM_PERIOD = re.compile(r"\b(?:10-[KQ](?:/A)?|8-K|20-F|S-1|DEF\s?14A|Q[1-4]|H[12]|FY\s?'?\d{2,4}|(?:Item|Note|Part)\s+\d+[A-Z]?)\b", re.I)`
  - Keep the existing bare-year rule.
  - Add the three optional fields and fill them in the facts tool.
- [ ] **Step 4: Run the tests and confirm they pass.** Same command, plus `uv run pytest tests/unit/agent -q`.
- [ ] **Step 5: Commit.** Message: `fix(verify): ignore form/period tokens in numeric claims; facts carry metric and period`.

### Task 2: Semantic numeric verification (unit, scale, metric, period, direction)

**Files:**
- Modify: `backend/src/filing_analyst/agent/verify.py`
- Create: `backend/src/filing_analyst/answers/semantics.py`, which holds the metric phrases, the direction words and the year mentions
- Test: `backend/tests/unit/agent/test_verify_adversarial.py`

**Interfaces:**
- **Consumes:** the Task 1 `FactRefModel.metric` / `fiscal_year`, and `claim_numbers`.
- **Produces** (in `answers/semantics.py`):
  - `METRIC_PHRASES: dict[str, tuple[str, ...]]`, covering every `Metric` in `agent/tools/facts.py`, built from `config/synonyms.yaml`'s terms plus "total assets", "total liabilities", "stockholders' equity", "shareholders' equity", "operating cash flow", "cash from operations", "shares outstanding", "earnings per share", "eps", "gross profit"
  - `metrics_named(text) -> set[str]`
  - `years_named(text) -> set[int]`, which reads "fiscal 2024", "FY2024", "FY24" and "2024"
  - `direction(text) -> Literal["up", "down"] | None`. Only words for a change over time count. Down words: fell, declined, decreased, dropped, shrank, contracted. Up words: rose, grew, increased, climbed, expanded. Comparatives ("higher", "lower") and the ambiguous "up" / "down" are excluded.
  - `table_scales(chunk_text) -> tuple[Decimal, ...]`:
    - "in thousands" gives `(1, 10**3)`; "in millions" gives `(1, 10**6)`; "in billions" gives `(1, 10**9)`
    - otherwise `(1,)`
    - matching is case-insensitive and looks only at the first 400 characters
- **`verify.py` rules** (a number is supported by a candidate only when all of these hold):
  1. **Value:** it is `_close` under the existing tolerances.
  2. **Unit:** the units are compatible. Fact `USD` ↔ claim `USD`/None; `USD/shares` ↔ `USD/share`; `shares` ↔ `shares`/`USD`/None (the existing "billion shares" quirk); a calc result ↔ any claim unit; chunk numbers ↔ their own parsed unit or None.
  3. **Metric:** for fact candidates, if `metrics_named(claim)` is non-empty, it contains `fact.metric`. A fact with `metric=None` skips this check.
  4. **Period:** for fact candidates, if `years_named(claim)` is non-empty, it contains `fact.fiscal_year`. A fact with `fiscal_year=None` skips this check.
- **Direction rule:** if `direction(claim)` is not None, at least one of these must agree:
  - a cited `CalcRef` with a result of the matching sign
  - two cited facts with the same `metric` and `company_cik` whose later-`period_end` value minus the earlier one has the matching sign
  - a cited chunk whose `direction(text)` is the same

  Otherwise the claim is removed.
- **Chunk candidates** are scaled with `table_scales(ev.text)`, not all four scales.

- [ ] **Step 1: Write the failing adversarial suite.** Each test asserts verified or removed:
  - `wrong_metric`: "Net income was $391.0 billion" citing the revenue fact is **removed**.
  - `wrong_year`: "FY2023 revenue was $391.0 billion" citing the FY2024 fact is **removed**.
  - `unsupported_direction`: "Revenue fell to $391.0 billion" citing only the fact is **removed**.
  - `supported_direction_calc`: "Revenue rose 2.0% to $391.0 billion" citing calc 2.02 and the fact is **verified**.
  - `supported_direction_two_facts`: "Revenue rose from $383.3B to $391.0B" citing the FY2023 and FY2024 revenue facts is **verified**.
  - `wrong_unit`: "EPS was 6.08%" citing a `USD/shares` fact of 6.08 is **removed**.
  - `scale_from_header`: the chunk "(in millions) Net sales 391,035" with the claim "$391.0 billion" is **verified**; the same chunk with "$391.0 million" is **removed**.
  - `no_header_no_rescale`: a chunk "Net sales 391,035" with no header and the claim "$391.0 billion" is **removed**.
  - `metric_none_old_fact`: a fact without `metric` still verifies "revenue was $391.0 billion".
  - `two_numbers_one_bad`: "Revenue was $391.0B and net income $93.7B" citing the revenue fact only is **removed**.
- [ ] **Step 2: Run and confirm the expected failures.** Run `uv run pytest tests/unit/agent/test_verify_adversarial.py -q`. At least the wrong_metric, wrong_year, unsupported_direction, wrong_unit and scale tests fail.
- [ ] **Step 3: Implement `answers/semantics.py` and the rules above in `verify.py`.** The `_numeric_status` signature is unchanged.
- [ ] **Step 4: Run the new and old verify tests and confirm they pass.** Run `uv run pytest tests/unit/agent -q`. Update `fact()` in `test_verify.py` to set `metric="revenue", fiscal_year=2024`.
- [ ] **Step 5: Commit.** Message: `feat(verify): numeric claims must agree on metric, period, unit, scale and direction`.

### Task 3: NLI off the event loop, batched, contradiction-aware; narrowed citation spans

**Files:**
- Modify: `backend/src/filing_analyst/agent/nli.py`, `backend/src/filing_analyst/agent/verify.py`, `backend/src/filing_analyst/agent/nodes.py` (`verify`, `render_answer._key`)
- Test: `backend/tests/unit/agent/test_verify.py`, `backend/tests/unit/agent/test_graph.py`, `backend/tests/integration/agent/test_nli_offloop.py`

**Interfaces:**
- **Produces:**
  - `NliScores(entailment: float, contradiction: float)`, a frozen dataclass.
  - `NliModel` protocol: `scores(pairs: list[tuple[str, str]]) -> list[NliScores]`. One ONNX run per batch of up to 16 pairs; the inputs are padded.
  - `entailment()` is removed. All callers and fakes move to `scores`.
- **Rules:**
  - A textual claim is verified when the best window has `entailment >= threshold` and `entailment > contradiction`. The threshold is still a parameter; Task 10 calibrates it.
  - Numeric claims citing chunks get a second check. Mask the numbers in both the window and the claim (replace each match of `_NUM` with "X"). If, for every window, `contradiction > entailment`, the claim is removed. This catches "rose" against "declined".
  - **Supporting window span:**
    - Windows are built from sentence spans: offsets come from `_SENTENCE` `finditer`, not from re-joining.
    - When a chunk claim is verified and `len(ev.text) == ref.char_end - ref.char_start`, the kept citation becomes `ref.model_copy(update={"char_start": ref.char_start + w_start, "char_end": ref.char_start + w_end})`.
    - `SourcePanel` already highlights narrowed spans.
  - The evidence lookup keys in `verify.py` and `render_answer` ignore the span: chunk refs key by `chunk_id`.
  - The `verify` node runs `await asyncio.to_thread(verify_answer, draft, evidence, deps.nli, deps.nli_threshold)`. `AgentDeps` gains `nli_threshold: float = 0.5`.

- [ ] **Step 1: Write the failing tests.**
  - `test_contradiction_beats_entailment_removed`: a fake returns (0.6, 0.8) and the claim is removed.
  - `test_masked_direction_contradiction_removes_numeric_chunk_claim`: the fake contradicts the masked pair "Revenue rose to X" / "Net sales declined to X", and the claim is removed.
  - `test_verified_chunk_citation_narrowed_to_window`: the char span equals the second sentence's offsets.
  - `test_render_answer_sources_survive_narrowed_span`: the Sources list still has 1 entry.
  - **Integration** `test_verify_does_not_block_event_loop`:
    - A fake NLI sleeps 0.3 s synchronously per batch.
    - While the verify node runs, a concurrent `asyncio.sleep(0.05)` ticker records more than 3 ticks.
    - Before the change it records at most 1.
- [ ] **Step 2: Run them and confirm they fail.**
- [ ] **Step 3: Implement.**
  - `OnnxNli.scores` uses `self._tok.encode_batch` with padding enabled (`enable_padding()`), and softmax per row. The contradiction label index is read from `id2label` the same way as entailment.
- [ ] **Step 4: Run all agent tests and confirm they pass.** Run `uv run pytest tests/unit/agent tests/integration/agent -q`.
- [ ] **Step 5: Commit.** Message: `perf(verify): batched NLI off the event loop; reject contradictions; cite the supporting window`.

### Task 4: Calculator input check by parsed value

**Files:**
- Modify: `backend/src/filing_analyst/agent/tools/calculate.py` (`_resolve`, remove `_digits`)
- Test: `backend/tests/unit/agent/test_calculate_inputs.py`

**Interfaces:**
- `_resolve` accepts a chunk value only when `extract_numbers(inp.value)` yields exactly one number `v`, and `v` equals (exactly, as a Decimal) one of `extract_numbers(ev.text)` values. Comparison is raw, before scale words, so both sides parse the same way.
- The resolved variable is `v`. Parenthesised negatives come through as negatives.

- [ ] **Step 1: Write the failing tests.**
  - `"1,035,383"` against "391,035 and 383,285" is refused with `forbidden`.
  - `"391,035"` is accepted as `Decimal(391035)`.
  - `"(1,234)"` against "Net loss (1,234)" resolves to `Decimal(-1234)`.
  - `"391"` against "391,035" is refused.
  - `"12 and 13"` (two numbers) is refused.
- [ ] **Step 2: Run them and confirm the fabricated-input case currently passes the check** (so the test fails).
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run `uv run pytest tests/unit/agent -q tests/security/test_sandbox.py` and confirm it passes.**
- [ ] **Step 5: Commit.** Message: `fix(calculate): filing-passage inputs must equal a parsed number in the passage`.

### Task 5: Schema-constrained LLM output with repair and truncation retry

**Files:**
- Modify: `backend/src/filing_analyst/llm/types.py` (`ChatRequest.json_schema`), `llm/config.py` (`ProviderConfig.json_schema: bool = False`), `llm/provider.py` (`build_payload`), `config/llm.yaml`
- Create: `backend/src/filing_analyst/llm/structured.py`, `backend/src/filing_analyst/agent/outputs.py`
- Modify: `agent/nodes.py` (plan, `_rewrite`, answer), `evals/naive.py` (`parse_answer` and its request)
- Test: `tests/unit/llm/test_structured.py`, `tests/unit/llm/test_provider.py`, `tests/contract/` (recorded fixtures)

**Interfaces:**
- **Request and payload:**
  - `ChatRequest.json_schema: dict[str, Any] | None = None`. When it is set, `response_format` must be `"json_object"`.
  - `build_payload(..., json_schema=cfg.json_schema)` sends `{"type": "json_schema", "json_schema": {"name": "output", "schema": schema, "strict": False}}` when the provider supports it, and otherwise `{"type": "json_object"}`.
  - The cache key already includes the full request.
- **The structured-call helper:** `async def structured(chat: Callable[[ChatRequest], Awaitable[ChatResponse]], req: ChatRequest, model: type[T]) -> tuple[T | None, list[ChatResponse], str | None]`. It returns (object, responses for accounting, failure reason).
  - It sets `json_schema=model.model_json_schema()`.
  - If `finish_reason == "length"`, it retries once with `max_tokens * 2` (capped at 4,000).
  - If validation fails, it retries once with an extra user message: `"Your previous reply was invalid: {error summary, at most 300 chars}. Reply again with JSON matching the schema."`
  - After that it returns `(None, responses, "invalid_output" | "truncated_output")`.
- **Output models** in `agent/outputs.py`:
  - `PlanOut(steps: list[str] (max 5), companies: list[str] (max 4))`
  - `RewriteOut(question: str)`
  - `DraftClaimOut(text: str, kind: Literal["numeric","textual"], citations: list[str])`
  - `DraftOut(abstain: bool, abstain_reason: str | None, claims: list[DraftClaimOut], final_claim: int | None, leader: str | None)`
  - Field descriptions carry the prompt guidance:
    - `final_claim` is the 0-based index of the claim that states exactly what the question asks.
    - `leader` is for "which is higher" questions: the company that ranks first.
  - The unused `answer` field is gone. The naive pipeline uses `DraftOut` with `citations: list[str]` holding `"1"`, `"2"` and so on.
- **Prompts:** drop the inline JSON shape from `ANSWER_SYSTEM` and `PLAN_SYSTEM` (the schema carries it now).
- **Answer schema:** `Answer` gains `final_claim: int | None = None`, `leader: str | None = None` and `partial: bool = False`.
- **Provider support** in `llm.yaml`: `json_schema: true` for groq, gemini and ollama. Only after Step 6 records contract fixtures proving it.

- [ ] **Step 1: Write the failing tests.**
  - `test_payload_json_schema_when_supported` and `test_payload_falls_back_to_json_object`.
  - `test_structured_repairs_once`: a fake chat returns invalid then valid output, giving 2 responses and an object.
  - `test_structured_length_retry_doubles_tokens`.
  - `test_structured_gives_up_with_reason` (invalid twice).
  - `test_answer_node_abstains_invalid_output`: the reason is `invalid_output`.
- [ ] **Step 2: Run them and confirm they fail.**
- [ ] **Step 3: Implement the types, provider, helper and output models. Switch plan, rewrite, answer and naive over to them.** All responses go into `_spent` for usage.
- [ ] **Step 4: Run `uv run pytest tests/unit -q` and confirm it passes.**
- [ ] **Step 5: Record contract fixtures.** Use real calls (keys from `.env`, Ollama local), one per provider: a `DraftOut` request that must validate. Store them under `tests/fixtures/llm/json_schema_<provider>.json`, with a contract test that replays each one. If a provider rejects `json_schema`, set its flag to `false` and note that in `llm.yaml`.
- [ ] **Step 6: Commit.** Message: `feat(llm): schema-constrained outputs with one repair and one truncation retry`.

### Task 6: "Answers the question" check

**Files:**
- Modify: `backend/src/filing_analyst/agent/verify.py`, `backend/src/filing_analyst/answers/semantics.py`, `agent/nodes.py` (answer → `Answer.final_claim` / `leader`; respond → partial copy)
- Test: `backend/tests/unit/agent/test_verify_adversarial.py`

**Interfaces:**
- **Produces:**
  - `asks_for_computation(question: str) -> bool`, true for: margin, growth, grew/increase/decrease "by what percent", "how much (more|less|higher|lower)", "by how much", ratio, CAGR, difference, change, "free cash flow", "per cent".
  - `verify_answer(draft, evidence, nli, threshold=0.5, question: str | None = None)`.
- **Behaviour:**
  - After filtering, `final_claim` is remapped to the kept claim's index, or set to None if that claim was removed.
  - When `question` asks for a computation and the final claim is missing, or cites no `CalcRef` (and, for a comparison, cites fewer than two facts or calcs), the answer is kept with `partial=True` and `confidence` capped at 0.5.
  - `respond` prefixes the markdown with: `"**Partial answer:** I couldn't verify the calculation you asked for; the figures below are verified inputs."`
  - The `verify` event gains a `partial: bool` field. Add it to `VerifyEvent` in `agent/events.py` with default False.

- [ ] **Step 1: Write the failing tests.**
  - `test_margin_question_with_only_inputs_is_partial`.
  - `test_margin_question_with_verified_calc_not_partial`.
  - `test_final_claim_index_remapped_after_removal`.
  - `test_lookup_question_never_partial`.
- [ ] **Step 2: Run them and confirm they fail.**
- [ ] **Step 3: Implement.** The frontend needs no change: the partial banner is in the markdown, and `lib/types.ts` gets an optional `partial?: boolean`.
- [ ] **Step 4: Run `uv run pytest tests/unit/agent -q` and `cd ../frontend && npm test -- --run`, and confirm both pass.**
- [ ] **Step 5: Commit.** Message: `feat(verify): calculation questions without a verified computed value are partial answers`.

### Task 7: Gold locator: rounding-aware cell match, grouped per company

**Files:**
- Modify: `backend/src/filing_analyst/evals/locate.py`, `evals/metrics.py`, `evals/runner.py` (the retrieval branch and `_retrieval_summary`)
- Test: `backend/tests/unit/evals/test_locate.py` (pure functions), `backend/tests/integration/evals/test_locate_db.py` (one DB test)

**Interfaces:**
- **Produces:**
  - `cell_matches(displayed: ParsedNumber, value: Decimal, scale: int, per_share: bool) -> bool`:
    - True when `abs(displayed.value * scale - value) <= Decimal("0.5") * 10**(-decimals(displayed)) * scale`
    - and either `per_share` is true or `displayed` has at least 3 significant digits
    - and `abs(displayed.value) * scale >= abs(value) / 10`, a sanity floor that rejects "0"
  - `gold_groups(sm, q, strategy, tenant_id) -> dict[str, set[UUID]]`, keyed by company CIK. The key is the fact's `cik`; for a `SectionLocator` it comes from `select cik from filings where accession = :a`; for notes it is `"note"`.
  - `gold_chunk_ids` stays as the union, for the existing callers.
  - In `metrics.py`:
    - `hit_at_k(retrieved, groups: dict[str, set[UUID]], k) -> float | None` is 1.0 only when **every** group has a chunk in the top k
    - `evidence_recall_at_k(...)` is the fraction of groups covered
    - `mrr` uses the union
- **Behaviour:** negative facts match `(1,234)` cells because `extract_numbers` already parses parentheses as negative. The retrieval tier stores `"recall_at_10"` too, and the summary reports it.

- [ ] **Step 1: Write the failing tests.**
  - `test_eps_does_not_match_zero_in_millions_table`: 14.87 against the text "0" at scale 10**6 is False.
  - `test_eps_matches_unscaled_cell`.
  - `test_loss_in_parentheses_matches`: −1,234,000,000 against "(1,234)" at 10**6 is True.
  - `test_rounded_cell_matches_within_half_unit`: 391,035,000,000 against "391,035" at 10**6 is True; against "391,036" it is False.
  - `test_comparison_hit_requires_both_companies`.
  - `test_evidence_recall_half_for_one_of_two`.
  - **DB test:** a seeded table chunk with "Diluted EPS 6.08" and "0" cells gives exactly one gold chunk for the EPS fact.
- [ ] **Step 2: Run them and confirm they fail.**
- [ ] **Step 3: Implement.** `_fact` parses the chunk's numbers once per chunk and replaces `_formats` substring matching.
- [ ] **Step 4: Run `uv run pytest tests/unit/evals tests/integration/evals -q` and confirm it passes.**
- [ ] **Step 5: Commit.** Message: `fix(evals): rounding-aware gold cell matching; comparison hits need every company`.

### Task 8: Metric honesty

**Files:**
- Modify: `backend/src/filing_analyst/evals/metrics.py`, `evals/runner.py` (`_finish`), `evals/agent_pipeline.py`, `evals/naive.py`, `evals/hybrid.py`, `evals/report.py`, `answers/numbers.py`
- Test: `backend/tests/unit/evals/test_metrics.py`, `tests/unit/evals/test_report.py`, `tests/unit/agent/test_agent_pipeline.py`

**Interfaces:**
- **Grading:**
  - `final_text(answer: Answer) -> str | None` returns the text of `answer.claims[answer.final_claim]`, or None.
  - Numeric questions are graded with `numeric_match(expected, final_text)`; no final claim means incorrect.
  - Comparisons with `meta["higher"]` also need `leader_matches(answer.leader, higher_ticker, names)`. That is true when the normalized leader equals the ticker, or the company name starts with the leader's first word (case-insensitive). `names: dict[str, str]` (ticker → company name) is loaded once per run from `companies`.
  - `score_question(..., names: dict[str, str] | None = None)`.
- **Summary and errors:**
  - `aggregate(scores, questions, errors: list[str] = [])`. Each errored question counts as `correct=False` in `correct` and `numeric_accuracy` (where applicable).
  - New metrics: `coverage` (answered among answerable) and `accuracy_when_answered` (correct among answered and answerable).
  - `Scores` gains `graded_value: str | None` (the graded text, for the failure report).
- **Cost:**
  - `PipelineOutput.cost_usd` is computed from the recorded responses × `cfg.prices`, keyed `"{provider}/{model}"`. Missing prices give None; Ollama gives 0.
  - `PipelineOutput` gains `cache_hits: int`.
- **Latency:**
  - The `eval_results` row keeps the latency.
  - `report.py` shows latency p50/p95 **over questions with `cache_hits == 0`**, stating n, plus the cache-hit share. Cache hits are stored in `output["cache_hits"]`.

- [ ] **Step 1: Write the failing tests.**
  - `test_numeric_graded_on_final_claim_only`: the prose contains the expected number in a non-final claim, so the question is incorrect.
  - `test_comparison_wrong_leader_incorrect`.
  - `test_errors_count_as_wrong`.
  - `test_coverage_and_accuracy_when_answered`.
  - `test_agent_cost_from_prices`.
  - `test_report_latency_excludes_cached`.
- [ ] **Step 2: Run them and confirm they fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run `uv run pytest tests/unit/evals tests/unit/agent -q` and confirm it passes.**
- [ ] **Step 5: Commit.** Message: `fix(evals): grade the final value, count errors, report coverage, real cost and uncached latency`.

### Task 9: Corpus fingerprint in the config hash

**Files:**
- Modify: `backend/src/filing_analyst/evals/runner.py` (`config_hash`, `_start`, `run_eval`)
- Create: `backend/src/filing_analyst/evals/fingerprint.py`
- Test: `backend/tests/integration/evals/test_fingerprint.py`

**Interfaces:**
- `PARSER_VERSION = "2026-10-28"`: a constant in `ingest/pipeline.py`, bumped when parsing or chunking changes.
- `async def corpus_fingerprint(sm, strategy: str, embedding_model: str, reranker: str | None) -> str` hashes four things with SHA-256:
  - `PARSER_VERSION`
  - the model ids
  - `select count(*), md5(string_agg(c.id::text || md5(c.text), ',' order by c.id)) from chunks c where c.strategy = :s and c.source_kind = 'filing'` (team notes are excluded, so per-team data doesn't change the hash)
  - `select count(*), max(id::text) from xbrl_facts`
- `config_hash(pipeline_config, golden_hash, pins, tier, corpus: str)`. Resume refuses to continue when the corpus has changed.

- [ ] **Step 1: Write the failing test.** Fingerprint A, insert one filing chunk, fingerprint B: A ≠ B. Inserting a team-note chunk leaves the fingerprint unchanged.
- [ ] **Step 2: Run it and confirm it fails.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run `uv run pytest tests/integration/evals tests/unit/evals -q` and confirm it passes.**
- [ ] **Step 5: Commit.** Message: `feat(evals): config hash includes a corpus fingerprint`.

### Task 10: NLI threshold calibration (programmatic labels)

**Files:**
- Create: `backend/src/filing_analyst/evals/nli_calibration.py`, `backend/evals/nli/v1.jsonl` (generated, committed)
- Modify: `backend/src/filing_analyst/scripts/evals.py` (an `nli-calibrate` command), `Makefile` (`eval-nli`), `config.py` (`nli_threshold`), `docs/adr/0010-*.md`
- Test: `backend/tests/unit/evals/test_nli_calibration.py`

**Interfaces:**
- **The labelled set (target ≥ 300 pairs, about 1:2 positive to negative):**
  - Built from the v1 narrative golden questions, which have a gold section, a quote and key points.
  - **Positives:** each key point paired with its gold section's windows.
  - **Hard negatives:**
    - (a) the key point against the same section key of a different company
    - (b) the key point with its numbers or direction words swapped (rose ↔ fell, increased ↔ decreased) against its own section
    - (c) the key point against a different section of the same filing
  - Every row carries `{"premise_ref", "hypothesis", "label": "entail"|"not", "construction": "a"|"b"|"c"|"pos"}`.
- **Splitting and choosing the threshold:**
  - `choose_threshold(scores: list[float], labels: list[bool], min_precision=0.9) -> float` picks the lowest threshold whose precision on positives is at least `min_precision`, maximizing recall.
  - A seeded 70/30 dev/test split. The ADR reports dev and test precision and recall at the chosen threshold, and the default 0.5.
- `settings.nli_threshold` flows into `AgentDeps.nli_threshold`.

- [ ] **Step 1: Write the failing tests** for `choose_threshold` (toy data with a known answer) and for split determinism.
- [ ] **Step 2: Run them and confirm they fail.**
- [ ] **Step 3: Implement. Generate the set against the live DB (`make eval-nli`). Write the ADR-0010 section "Calibration (2026-10-28)"** with the table, the construction, and the sentence: "Labels are by construction, not human-annotated."
- [ ] **Step 4: Run the unit tests and confirm they pass.** Then run `make eval-nli` and confirm it prints the chosen threshold.
- [ ] **Step 5: Commit.** Message: `feat(verify): NLI threshold calibrated on a constructed claim/evidence set`.

### Task 11: Re-baseline, reports, README, changelog, branch review

**Files:**
- Regenerate under `docs/reports/eval/`: retrieval, naive, hybrid and agent full runs, comparisons, failure analysis, follow-ups, and `docs/reports/cost-latency.md` (latency sections)
- Create: `docs/reports/eval/CHANGELOG.md`
- Modify: `README.md` (the results tables and the problem table row), `docs/demo-script.md` (segment 9 numbers)

- [ ] **Step 1: `make verify` passes** (ruff, mypy, all tests).
- [ ] **Step 2: Restart the stack on the new code** (`make up-gpu`, `make ollama-gpu`). Run `make eval-retrieval`, then the full evals for naive, hybrid and agent with the same pins as v1. Each run goes in the background and resumes with `RUN=<id>` on a provider quota stop.
- [ ] **Step 3: Write the reports** (`make eval-report RUN=...` for each, plus the comparison reports and `make eval-failures`). Re-read the failure analysis and rewrite its hand-written reading for the new numbers.
- [ ] **Step 4: Write `CHANGELOG.md`.** One table per metric: old → new, and *why it moved*, naming the commit. Grader changes are kept separate from agent changes.
- [ ] **Step 5: Update the README and the demo script with the new numbers.** Do not remove the pending gpt-oss-120b note.
- [ ] **Step 6: Commit.** Message: `docs(evals): M9 re-baseline with honest grading`.
- [ ] **Step 7: Whole-branch review.** One fresh reviewer on the most capable model reviews `ui-redesign..m9-correctness`. Fix the confirmed findings, then run `make verify` again.
