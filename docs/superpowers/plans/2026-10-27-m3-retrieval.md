# M3 Retrieval Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Hybrid retrieval where every stage has proven its value:
- keyword search (Postgres FTS) and vector search (pgvector), fused with RRF
- metadata filters extracted from the question and applied before search
- deterministic query rewriting
- a local CPU cross-encoder reranker

The retrieval benchmark (naive → hybrid → +rerank → +rewrite) and the chunking-strategy comparison choose the defaults, and both choices are recorded as ADRs.

**Architecture:**
- **`Retriever`** (roadmap §2) composes toggleable stages from a `RetrievalConfig`.
- Every query runs inside the caller's `tenant_session`, so RLS limits a team to public chunks plus its own notes.
- Filter extraction and rewriting are **LLM-free by default**: free, fast, deterministic and testable. An optional LLM rewrite exists behind a flag and is measured like everything else.
- The benchmark reuses the M2 harness `retrieval` tier.

**Tech Stack:** M0–M2 stack. Reranker: fastembed `TextCrossEncoder` (ONNX, CPU). The model is chosen in Task 6 between `Xenova/ms-marco-MiniLM-L-6-v2` and `BAAI/bge-reranker-base`, by measured recall and latency.

**Spec:** §7 (retrieval), §5.4 (chunking comparison), §13 (metrics). **Roadmap:** M3; §2 `Retriever.search(query, principal) -> list[RetrievedChunk]`, `RetrievalQuery`, `RetrievedChunk` (defined in M2 `evals/pipeline.py`; moved to `retrieval/types.py` in Task 1, with a re-export kept).

## Global Constraints

- **Inherited:** RLS fail-closed (every SQL runs in `tenant_session`); no model ids in code; `$0`; CPU only.
- **The PRIVATE rule holds.** A user question is PRIVATE, so the optional LLM rewrite runs with `DataClass.PRIVATE` (Groq or Ollama only). The benchmark over PUBLIC golden questions may use PUBLIC.
- **Strategy coverage:** strategy comparisons use only questions whose gold evidence lies in documents that have **all three** strategies (M1 speed-up). Every reported number states n.
- **Latency budget:** p95 retrieval latency (including rerank) is **at most 1.5 s on CPU** at k=8 with N=30 rerank candidates. A stage that breaks the budget without a measurable recall gain is turned off by default.
- **Defaults are decided by data and written down.** `config/retrieval.yaml` holds the chosen defaults. Each change cites the benchmark run id.

## Review Focus

1. **A question naming a company and year** ("Apple FY2023 risk factors"): the filters must narrow to AAPL FY2023 *before* top-k, so other companies' chunks can't crowd out the answer, and filtered HNSW search must still return k results (iterative scan). Test: Task 3 `test_filtered_vector_search_returns_k_with_iterative_scan`.
2. **Filter extraction picking up false positives:** tickers that are also words ("C", "MS", "KR", "DG") must not trigger filters from ordinary text like "a C-suite" or "MS in finance". Test: Task 4 `test_ambiguous_tickers_need_context`.
3. **Fusion with an empty side:** no keyword hits (a typo) or no vector hits after filtering must still return the other side's results. Test: Task 5 `test_rrf_with_empty_side`.
4. **Notes and public chunks fused together:** a team's own note can rank alongside filings, but another team's note never appears, even when it would score highest. Test: Task 2 `test_keyword_search_respects_tenant_scope` and Task 7 end-to-end.
5. **Multi-part questions** ("Compare JPM and BAC NII in FY2023"): sub-queries must each get their own filtered retrieval, and the merged list must contain evidence for both companies. Test: Task 7 `test_multi_part_question_retrieves_both_companies`.

---

## File Structure

```
backend/
├── config/retrieval.yaml                # chosen defaults + benchmark run ids (Task 8)
├── config/synonyms.yaml                 # financial synonym map (Task 4)
├── src/filing_analyst/retrieval/
│   ├── types.py                         # RetrievalQuery, Filters, RetrievedChunk, RetrievalConfig (Task 1)
│   ├── keyword.py                       # FTS search with filters (Task 2)
│   ├── vector.py                        # pgvector search with filters + iterative scan (Task 3)
│   ├── filters.py                       # question → Filters (Task 4)
│   ├── rewrite.py                       # multi-part split + synonym expansion (+ optional LLM) (Task 4)
│   ├── fusion.py                        # RRF (Task 5)
│   ├── rerank.py                        # cross-encoder reranker (Task 6)
│   └── retriever.py                     # Retriever composing stages (Task 7)
├── src/filing_analyst/evals/hybrid.py   # HybridPipeline for the M2 harness (Task 7)
└── src/filing_analyst/scripts/backfill.py  # re-embed a strategy for documents lacking it (Task 9)
docs/adr/0007-chunking-strategy.md       (Task 8)
docs/adr/0008-retrieval-stages.md        (Task 8)
docs/reports/eval/<date>-retrieval-benchmark.md (Task 8)
```

---

### Task 1: Retrieval types and config

**Files:**
- Create: `retrieval/types.py`
- Modify: `evals/pipeline.py` (re-export `RetrievedChunk` from `retrieval.types`)
- Test: `tests/unit/retrieval/test_types.py`

**Interfaces:**
- `Filters(tickers: frozenset[str] = frozenset(), fiscal_years: frozenset[int] = frozenset(), fiscal_periods: frozenset[str] = frozenset(), forms: frozenset[str] = frozenset(), section_keys: frozenset[str] = frozenset(), include_notes: bool = True)`
- `RetrievalQuery(text: str, filters: Filters = Filters(), k: int = 8)`
- `RetrievedChunk` (moved from M2, unchanged)
- `RetrievalConfig(strategy: Literal["fixed","section","section_tables"] = "section_tables", keyword: bool = True, vector: bool = True, fusion_k: int = 60, candidates: int = 30, rerank: bool = True, rerank_model: str = "Xenova/ms-marco-MiniLM-L-6-v2", rewrite: Literal["off","rules","llm"] = "rules", auto_filters: bool = True)`
  - `config_dict() -> dict` (feeds the M2 config hash)
  - `load_retrieval_config(path) -> RetrievalConfig` (YAML)

- [ ] Tests: defaults, YAML round-trip, frozen dataclasses, and the `evals.pipeline.RetrievedChunk` re-export still works. Run (fail), implement, run (pass). Commit `feat(retrieval): retrieval types and config`.

---

### Task 2: Keyword search (Postgres FTS)

**Files:**
- Create: `retrieval/keyword.py`
- Test: `tests/integration/retrieval/test_keyword.py`

**Interfaces:**
- **`async keyword_search(s: AsyncSession, q: RetrievalQuery, strategy: str, limit: int) -> list[tuple[UUID, float]]`:** `websearch_to_tsquery('english', :text)` against `chunks.tsv`, ranked by `ts_rank_cd(tsv, query, 32)`.
  - **Filters in SQL:** `strategy`, `company_cik = any(:ciks)` (tickers resolved through `companies`), `fiscal_year = any`, `fiscal_period = any`, `form = any`, `section_key = any`.
  - `include_notes=false` adds `source_kind = 'filing'`.
  - **Team notes:** they have no `section_key` and no `form`, so they're kept whenever their company and year filters match (notes carry `company_cik` and `fiscal_year`).

- [ ] **Tests (mini-corpus):**
  - "total net sales" ranks the income-statement chunks first
  - the filters narrow by ticker, year and section
  - `test_keyword_search_respects_tenant_scope`: a team-A note is visible to A and never to B
  - an empty or stop-word-only query returns `[]`

  Run (fail), implement, run (pass). Commit `feat(retrieval): postgres full-text keyword search with filters`.

---

### Task 3: Vector search with filtered HNSW

**Files:**
- Create: `retrieval/vector.py`
- Test: `tests/integration/retrieval/test_vector.py`

**Interfaces:**
- **`async vector_search(s, q: RetrievalQuery, query_vec: list[float], strategy: str, limit: int) -> list[tuple[UUID, float]]`:** cosine distance (`embedding <=> :v`) with the same filter SQL as Task 2 (shared helper `filter_clause(filters) -> (sql, params)` in `keyword.py`, imported here).
  - Before the query: `SET LOCAL hnsw.iterative_scan = relaxed_order` and `SET LOCAL hnsw.ef_search = 100`. These are pgvector ≥ 0.8 settings.
  - Results are re-sorted by distance (relaxed order).

- [ ] **Tests:**
  - `test_filtered_vector_search_returns_k_with_iterative_scan`: insert 2,000 random-vector chunks for other companies and 12 for AAPL FY2023; a filtered query returns all k=8 from AAPL FY2023
  - the score is 1 − distance
  - tenant scope as in Task 2

  Run (fail), implement, run (pass). Commit `feat(retrieval): filtered pgvector search with iterative HNSW scan`.

---

### Task 4: Filter extraction and rule-based rewriting

**Files:**
- Create: `retrieval/filters.py`, `retrieval/rewrite.py`, `config/synonyms.yaml`
- Test: `tests/unit/retrieval/test_filters.py`, `tests/unit/retrieval/test_rewrite.py`

**Interfaces:**
- **`extract_filters(text, companies: list[Company]) -> Filters`:**
  - **Tickers:** an exact uppercase ticker token. For ambiguous tickers (`C`, `MS`, `KR`, `DG`, `HD`, `LOW`, `COST`), only when it's followed or preceded by a company or market cue (`'s`, "stock", "shares", "Inc", a fiscal year), **or** the company name matches.
  - **Company names:** the case-insensitive first distinctive name word ("Apple", "JPMorgan", "Walmart"), from a `name_aliases` map built from the manifest plus a small hand alias list (`JPMorgan→JPM`, `Bank of America→BAC`, `Exxon→XOM`, `Home Depot→HD`, …).
  - **Years:** `(FY|fiscal)?\s?20\d\d` → `fiscal_years`.
  - **Periods:** `Q[1-4]` / "first|second|third|fourth quarter" → `fiscal_periods`; "annual|full year" → `FY`.
  - **Sections:** keywords → `section_keys`. "risk factor(s)" → `{"1A","II-1A"}`; "MD&A|management's discussion" → `{"7","I-2"}`; "legal proceedings" → `{"3","II-1"}`; "cybersecurity" → `{"1C"}`.
- **`rule_rewrite(text, filters, synonyms) -> list[RetrievalQuery]`:**
  - **Multi-part split:** comparisons across N≥2 tickers produce one query per ticker, with the filters narrowed to that ticker and the text unchanged.
  - **Synonym expansion:** the first matching synonym group (e.g. `revenue: [revenue, net sales, total net revenue, sales]`) is appended as an OR clause, built for `websearch_to_tsquery` (`"revenue" OR "net sales"`).
- **`async llm_rewrite(client, text, data_class) -> list[str]`:** role `fast`, JSON `{"queries": [...]}`, at most 3. Off unless `rewrite="llm"`.

- [ ] **Tests:**
  - `test_ambiguous_tickers_need_context` ("a C-suite memo" → no C; "Citigroup's 2023 NII" → C; "C 2024 10-K" → C)
  - names and aliases
  - year, quarter and section extraction
  - a multi-part comparison produces 2 queries
  - synonym OR clause formatting
  - determinism

  Run (fail), implement, run (pass). Commit `feat(retrieval): deterministic filter extraction and query rewriting`.

---

### Task 5: Reciprocal rank fusion

**Files:**
- Create: `retrieval/fusion.py`
- Test: `tests/unit/retrieval/test_fusion.py` (hypothesis)

**Interfaces:**
- **`rrf(rankings: dict[str, list[UUID]], k: int = 60) -> list[tuple[UUID, float, dict[str, int]]]`:** the score is Σ 1/(k + rank) over each list containing the id (rank 1-based). It returns ids sorted by score, then by the best single rank, then by id, plus the per-stage ranks (these become `stage_scores`).

- [ ] **Tests:**
  - known small example
  - `test_rrf_with_empty_side`
  - properties: an id appearing in both lists outranks the same-rank id appearing in one; the output is a permutation of the union; deterministic tie-breaks

  Run (fail), implement, run (pass). Commit `feat(retrieval): reciprocal rank fusion`.

---

### Task 6: Cross-encoder reranker

**Files:**
- Create: `retrieval/rerank.py`
- Test: `tests/unit/retrieval/test_rerank.py`, `tests/integration/test_reranker_model.py` (marker `model`)

**Interfaces:**
- `Reranker` protocol: `rerank(query: str, docs: Sequence[str]) -> list[float]`
- `CrossEncoderReranker(model_name, cache_dir, threads: int | None)`: fastembed `TextCrossEncoder`, run off the event loop with `asyncio.to_thread` by the caller
- `IdentityReranker` (tests): preserves the order

- [ ] **Tests:**
  - **Model test:** for "What drove iPhone revenue?", a relevant passage scores higher than an irrelevant one, for both candidate models.
  - **Latency micro-benchmark:** 30 pairs, recorded in the test output (not asserted).

  Commit `feat(retrieval): CPU cross-encoder reranker`.

---

### Task 7: Retriever composition and hybrid pipeline

**Files:**
- Create: `retrieval/retriever.py`, `evals/hybrid.py`
- Modify: `scripts/evals.py` (`--pipeline hybrid`, `--retrieval-config path`)
- Test: `tests/integration/retrieval/test_retriever.py`

**Interfaces:**
- **`Retriever(sm_app, embedder, reranker, companies, synonyms, config: RetrievalConfig, llm: LlmClient | None = None)`** with `async search(q: RetrievalQuery, principal: Principal | None) -> list[RetrievedChunk]`:
  1. If `auto_filters`: merge `extract_filters(q.text)` into `q.filters` (explicit filters win).
  2. Rewrite into sub-queries (`rules` or `llm`).
  3. For each sub-query, inside **one** `tenant_session` for the principal: keyword (if on) and vector (if on, query embedded once with `embed_query`), each limited to `config.candidates`.
  4. RRF across all lists and sub-queries.
  5. Rerank the top `candidates` if on.
  6. Return the top `q.k`, **guaranteeing at least ⌈k / n_subqueries⌉ per sub-query** when they have results (so comparisons keep both companies).

  `stage_scores` records the keyword rank, vector rank, rrf score and rerank score.
- **`HybridPipeline(retriever, llm)`:** the same answer prompt as `NaivePipeline` (prompt shared, from `evals/naive.py`), so the benchmark isolates retrieval.

- [ ] **Tests (mini-corpus, real embedder for retrieval quality checks):**
  - `test_multi_part_question_retrieves_both_companies`
  - explicit filters override extracted ones
  - turning each stage off changes the `stage_scores` keys accordingly
  - end-to-end tenant isolation with fused notes
  - latency of one search on the mini-corpus < 1.5 s (p95 over 20 runs)

  Commit `feat(retrieval): composable hybrid retriever and pipeline`.

---

### Task 8: Benchmark, strategy comparison, defaults, ADRs

**Files:**
- Create: `config/retrieval.yaml`, `docs/reports/eval/<date>-retrieval-benchmark.md`, `docs/adr/0007-chunking-strategy.md`, `docs/adr/0008-retrieval-stages.md`
- Modify: `scripts/evals.py` (`benchmark` subcommand), `README.md`

**Interfaces:**
- **`python -m filing_analyst.scripts.evals benchmark`** runs the M2 `retrieval` tier over this grid and writes one report table (recall@5, recall@10, MRR with CIs, p50/p95 latency, n):

  | Row | Configuration |
  |---|---|
  | 1 | **naive**: vector only, no filters, no rewrite, no rerank (`section_tables`) |
  | 2 | **+filters** |
  | 3 | **hybrid**: + keyword + RRF |
  | 4 | **+rerank** (each candidate model) |
  | 5 | **+rules rewrite** |
  | 6 | **+llm rewrite** (PUBLIC golden questions; uses free quota once, cached) |
  | 7 | **Strategy comparison:** the best configuration × {`fixed`, `section`, `section_tables`} over the subset of questions whose evidence documents have all three strategies |

- **Decision rule** (written in ADR-0008):
  - A stage stays on by default if recall@10 improves with **non-overlapping CIs**, *or* if it improves by ≥2pp on the point estimate while costing < 200 ms p95.
  - Otherwise it's off (or kept as an option), and the README says so honestly.
- **Strategy winner** (ADR-0007): the highest recall@10 on the subset, with the CI and n reported.
  - If the winner is **not** `section_tables`, Task 9's backfill runs for it.

- [ ] Run the benchmark, write the ADRs and `retrieval.yaml` with the run ids, and update the README with the benchmark table. Commit `docs: retrieval benchmark, chunking and retrieval-stage ADRs`.

---

### Task 9: Strategy backfill (only if needed)

**Files:**
- Create: `scripts/backfill.py`
- Test: `tests/integration/test_backfill.py`

**Interfaces:**
- **`python -m filing_analyst.scripts.backfill --strategy <name>`** enqueues `ingest_filing` jobs with a new idempotency key `f"backfill:{strategy}:{accession}:{PARSER_VERSION}"` and payload flag `"add_strategies": [strategy]`.
  - The `ingest_filing` handler, when `add_strategies` is set, **adds** chunks for those strategies to the existing document **in one transaction**, without replacing the document.
  - It's idempotent: if chunks for that strategy already exist, nothing happens.

- [ ] **Tests:** add a strategy to a document that lacks it, which is atomic and idempotent and leaves other strategies untouched. Run the backfill only if Task 8 picked a winner other than `section_tables`; otherwise record "not needed" in the ledger. Commit `feat(ingest): strategy backfill for existing documents`.

---

### Task 10: Re-baseline through the harness

- [ ] Run `make eval-full` with `--pipeline hybrid` using the chosen defaults (resumable). Publish the report next to the M2 naive baseline with a **delta table** (per type, with CIs).
- [ ] Update `evals/smoke/v1/baseline.json` and re-record smoke fixtures (`make eval-record-smoke`) so the CI gate tracks the new pipeline.
- [ ] Commit `docs: hybrid retrieval eval vs naive baseline`.

## M3 exit checklist (roadmap)
- [ ] The benchmark table is published; every stage justifies its cost or the README says it didn't.
- [ ] Chunking-strategy and retrieval-stage ADRs are written; defaults are in `config/retrieval.yaml` with run ids.
- [ ] The full eval with the hybrid pipeline is published against the naive baseline.
- [ ] `make ci` is green (smoke gate re-recorded), the whole-branch review is done, and the owner walkthrough is done.
