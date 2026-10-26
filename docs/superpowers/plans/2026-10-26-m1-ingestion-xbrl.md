# M1 Ingestion + XBRL Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ingest the full corpus idempotently into structured, searchable Postgres data:
- 32 companies, 4 sectors, FY2022–FY2024 10-K/10-Q filings plus amendments
- XBRL facts, versioned by filing and normalized to fiscal periods
- each filing parsed into Item sections and structured tables
- three chunking strategies, embedded on CPU

Team-private notes go through the same pipeline into RLS-protected chunks.

**Architecture:**
- **EDGAR client:** rate-limited, disk-cached, contact `User-Agent`.
- **Pure functions** for fiscal calendars, HTML→text+sections, tables and chunking. They take no I/O, so they get property and golden tests.
- **Postgres job queue:** `SKIP LOCKED`, worked by a new `worker` service under a new least-privilege role **`fa_worker`**.
- **One transaction per document:** document, sections, tables and chunks for all strategies, with embeddings.
- **Public corpus vs. private notes:** public SEC rows have `tenant_id IS NULL`. Team notes carry their `tenant_id`, and RLS shows a team its own rows plus the public ones.

**Tech Stack:** M0 stack, plus `lxml` (HTML), `fastembed` (ONNX, CPU embeddings, no torch), `pgvector` (Python adapter), `pypdf` (note PDFs) and `hypothesis` (property tests).

**Spec:** `docs/superpowers/specs/2026-10-23-agentic-rag-filing-analyst-design.md` (§5, §6 notes, §17, §18). **Roadmap:** `docs/superpowers/plans/2026-10-23-roadmap.md` (M1, §2 contracts `EvidenceRef`, `IngestionJob`, `FinancialFacts.lookup`).

## Global Constraints

- All M0 Global Constraints still apply: Python 3.12, `uv`, pinned `pgvector/pgvector:0.8.6-pg16`, RLS fail-closed, `set_config` only, no secrets in the repo, `$0`, no GPU.
- **SEC fair access:**
  - Every SEC request sends `User-Agent` from the env var **`SEC_USER_AGENT`**, in the form "Name email". **It is never hard-coded or defaulted.**
  - At most **5 requests/second** (`FA_SEC_RATE_LIMIT_PER_S`, default 5, hard ceiling 10).
  - Responses are cached on disk under `FA_DATA_DIR` (default `data/`, gitignored), so a re-run makes no network calls.
- **No corpus data in the repo**, except trimmed or gzipped **test fixtures** under `backend/tests/fixtures/sec/`.
- **Embeddings:** model `BAAI/bge-small-en-v1.5` via fastembed, **dimension 384** (the column type is `vector(384)`). Model name and dimension live in Settings; a mismatch fails at startup.
- **Parser version:** a constant `PARSER_VERSION = "1"` in `ingest/version.py`. It's part of every document's idempotency key; bumping it re-ingests.
- **Chunk strategies** (exact identifiers): `fixed`, `section`, `section_tables`. Every document gets chunks for all three.
- **Section keys** (exact form):
  - 10-K: `"1"`, `"1A"`, `"1B"`, `"1C"`, `"2"` … `"7"`, `"7A"`, `"8"`, `"9"`, `"9A"`, `"9B"`, `"9C"`, `"10"` … `"16"`
  - 10-Q: `"I-1"`, `"I-2"`, `"I-3"`, `"I-4"`, `"II-1"`, `"II-1A"`, `"II-2"` … `"II-6"`
- **Fiscal periods** (exact labels): `FY`, `Q1`, `Q2`, `Q3`, `Q4`, `H1`, `9M`, `I` (instant, e.g. balance sheet).
- **Roles:**
  - `fa_worker`: `NOSUPERUSER NOBYPASSRLS`. The only role that writes the public corpus.
  - `fa_app` (the API): **read-only** on public corpus tables. It writes only its own team's `notes` and `jobs`.

## Review Focus

1. **Large filers whose 2022 filings aren't in the `recent` block of the submissions API** (banks file thousands of forms). The paginated `filings.files[]` pages must be followed, or FY2022 is silently missing. Test: Task 3 `test_submissions_follow_older_pages`.
2. **52/53-week fiscal years:** the period end differs from the nominal fiscal-year end by a few days (Apple FY2023 ended 2023-09-30 against FYE `0928`; Costco). They must get the right fiscal year and not be off by one. Test: Task 4 `test_52_53_week_year_ends_map_to_same_fiscal_year`.
3. **Table-of-contents lines that look like "Item 1A. Risk Factors".** They must not start sections; the real heading later in the document must. Test: Task 6 `test_toc_entries_do_not_start_sections`.
4. **A 10-K/A amending an already-ingested 10-K.** The original's document and facts stay intact. `as_reported` returns the original value and `latest` returns the amended one. Test: Task 5 `test_amendment_versions_facts`.
5. **Worker killed mid-job:** the lease expires, the job is reclaimed and re-run, and the result is identical, with no duplicate documents or chunks. Test: Task 11 `test_rerun_after_crash_is_idempotent`.

---

## File Structure

```
backend/
├── config/
│   ├── corpus.yaml                # 32 tickers by sector, pinned CIKs + fiscal-year ends (Task 1)
│   └── concepts.yaml              # canonical metric → ordered us-gaap concepts (Task 1)
├── migrations/versions/
│   ├── 0005_corpus.py             # fa_worker role, companies/filings/sections/filing_tables/xbrl_facts,
│   │                              # documents/chunks (RLS), notes (RLS) (Task 2)
│   └── 0006_jobs.py               # jobs (RLS) + jobs.* definer functions (Task 10)
├── src/filing_analyst/
│   ├── corpus/manifest.py         # load/validate corpus.yaml + concepts.yaml (Task 1)
│   ├── sec/client.py              # EdgarClient: rate limit, UA, retries, disk cache (Task 3)
│   ├── sec/submissions.py         # filing listing incl. older pages, scope filter (Task 3)
│   ├── fiscal.py                  # fiscal year/period math (Task 4)
│   ├── xbrl/facts.py              # companyfacts → normalized facts; FinancialFacts.lookup (Task 5)
│   ├── ingest/version.py          # PARSER_VERSION
│   ├── ingest/html.py             # HTML → NormalizedDoc (text, blocks, offsets, dei) (Task 6)
│   ├── ingest/sections.py         # Item detection (Task 6)
│   ├── ingest/tables.py           # table grid, numbers, scale, rendering (Task 7)
│   ├── ingest/chunking.py         # 3 strategies (Task 8)
│   ├── ingest/embed.py            # Embedder protocol, FastEmbedder, HashEmbedder (tests) (Task 9)
│   ├── ingest/store.py            # atomic document write (Task 11)
│   ├── ingest/pipeline.py         # ingest_filing / ingest_company / load_xbrl handlers (Task 11)
│   ├── jobs/queue.py              # enqueue/claim/complete/fail/reap via jobs.* fns (Task 10)
│   ├── jobs/worker.py             # Worker runtime + `python -m filing_analyst.jobs.worker` (Task 10)
│   ├── notes/safety.py            # PiiRedactor, InjectionScanner (basic; M6 hardens) (Task 12)
│   ├── notes/router.py            # notes API + tag suggestions (Task 12)
│   ├── notes/pipeline.py          # ingest_note handler (Task 12)
│   ├── jobs/router.py             # jobs status API (Task 13)
│   └── scripts/ingest.py          # CLI: validate-manifest, sample, all (Tasks 1, 13, 14)
└── tests/fixtures/sec/            # trimmed JSON + gzipped filing HTML (Task 3)
docs/adr/0004-postgres-job-queue.md          (Task 10)
docs/adr/0005-filing-parsing-and-fiscal-normalization.md (Task 14)
docs/reports/m1-ingestion.md                 (Task 14)
```

---

### Task 1: Corpus manifest, concept map, settings

**Files:**
- Create: `config/corpus.yaml`, `config/concepts.yaml`, `corpus/manifest.py`, `scripts/ingest.py` (`validate-manifest` subcommand)
- Modify: `config.py`, `.env.example`
- Test: `tests/unit/test_manifest.py`

**Interfaces:**
- **New `Settings` fields:**
  - `sec_user_agent: str | None = None` (env `SEC_USER_AGENT`, no `FA_` prefix: use `validation_alias`)
  - `sec_rate_limit_per_s: float = Field(5.0, gt=0, le=10)`
  - `data_dir: Path = Path("data")`
  - `embedding_model: str = "BAAI/bge-small-en-v1.5"`
  - `embedding_dim: int = 384`
  - `db_worker_url: SecretStr | None = None`
  - `worker_concurrency: int = Field(2, ge=1, le=8)`
  - `job_lease_s: int = 600`
- **Produces:**
  - `Company(ticker, cik: str /*10-digit zero-padded*/, name, sector: Literal["big_tech","banks","retail","energy"], fiscal_year_end: str /*"MMDD"*/)`
  - `Corpus(companies: list[Company], forms: frozenset[str], fiscal_years: range)` with `forms = {"10-K","10-Q","10-K/A","10-Q/A"}` and `fiscal_years = range(2022, 2025)`
  - `load_corpus(path) -> Corpus`
  - `ConceptMap = dict[str, list[str]]` (metric → ordered concepts), and `load_concepts(path) -> ConceptMap`
- **`corpus.yaml`:** tickers fixed by this plan.

  | Sector | Tickers |
  |---|---|
  | big_tech | AAPL MSFT NVDA GOOGL AMZN META ORCL CSCO |
  | banks | JPM BAC C WFC GS MS USB PNC |
  | retail | WMT COST TGT HD LOW TJX DG KR |
  | energy | XOM CVX COP SLB EOG OXY PSX MPC |

  CIK, name and fiscal-year end are **not typed by hand**. `python -m filing_analyst.scripts.ingest validate-manifest --write` resolves them from SEC `company_tickers.json` and each company's submissions `fiscalYearEnd`, then writes them into the YAML. Plain `validate-manifest` checks that the pinned values still match SEC.
- **`concepts.yaml`** (initial; extend when M2 question generation needs more):
  - `revenue`: `[RevenueFromContractWithCustomerExcludingAssessedTax, Revenues, SalesRevenueNet, RevenuesNetOfInterestExpense]`
  - `net_income`: `[NetIncomeLoss, ProfitLoss]`
  - `operating_income`: `[OperatingIncomeLoss]`
  - `gross_profit`: `[GrossProfit]`
  - `eps_diluted`: `[EarningsPerShareDiluted]`
  - `total_assets`: `[Assets]`
  - `total_liabilities`: `[Liabilities]`
  - `stockholders_equity`: `[StockholdersEquity]`
  - `operating_cash_flow`: `[NetCashProvidedByUsedInOperatingActivities]`
  - `capex`: `[PaymentsToAcquirePropertyPlantAndEquipment]`
  - `net_interest_income`: `[InterestIncomeExpenseNet, InterestIncomeExpenseAfterProvisionForLoanLoss]`
  - `shares_outstanding`: `[EntityCommonStockSharesOutstanding]` (dei)

- [ ] **Step 1: Write the failing tests.**

```python
def test_corpus_loads_32_companies_in_4_sectors(): ...       # shipped corpus.yaml; 8 per sector; ciks 10 digits; fye MMDD
def test_corpus_rejects_duplicate_ticker_or_bad_sector(tmp_path): ...  # ValueError
def test_concepts_load_and_every_metric_nonempty(): ...
def test_sec_user_agent_requires_email_shape(monkeypatch):
    monkeypatch.setenv("SEC_USER_AGENT", "no email here")
    with pytest.raises(ValidationError): Settings(_env_file=None)
def test_rate_limit_ceiling(monkeypatch): ...                 # FA_SEC_RATE_LIMIT_PER_S=11 → ValidationError
```

- [ ] **Step 2: Run.** Expected: FAIL. **Step 3: Implement.** The `sec_user_agent` validator requires `\S+@\S+\.\S+` somewhere in the string.
- [ ] **Step 4: Owner action.** Add `SEC_USER_AGENT="Your Name your@email"` to `.env`. Then run `make validate-manifest-write` (= `validate-manifest --write`). Expected: 32 rows pinned. Commit `corpus.yaml`.
- [ ] **Step 5: Run.** Expected: PASS. Commit: `feat(corpus): manifest, concept map and ingestion settings`.

---

### Task 2: Corpus schema, `fa_worker` role, RLS

**Files:**
- Create: `migrations/versions/0005_corpus.py`
- Modify: `db/models.py`, `tests/integration/test_rls.py` (exempt list), `tests/conftest.py` (`worker_engine` fixture, `FA_WORKER_DB_PASSWORD`), `.env.example`
- Test: `tests/integration/test_corpus_schema.py`

**Interfaces:**
- **Role `fa_worker`:** created like `fa_app` in 0001 (password from env `FA_WORKER_DB_PASSWORD`, `format(%L)`), with `LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE`.
- **Public tables** (no `tenant_id`; added to `RLS_EXEMPT` with a comment "public SEC data"):
  - `companies(cik text pk, ticker citext unique, name, sector, fiscal_year_end text)`
  - `filings(accession text pk, cik → companies, form, filing_date date, report_date date, fiscal_year int, fiscal_period text, primary_document text, is_amendment bool, source_url text, content_hash bytea, parser_version text, ingested_at timestamptz)`
  - `sections(id uuid pk, document_id → documents on delete cascade, key text, title text, ordinal int, char_start int, char_end int)`
  - `filing_tables(id uuid pk, document_id → documents on delete cascade, section_key text null, ordinal int, caption text null, scale bigint, unit text null, grid jsonb, text_rendering text, char_start int, char_end int)`
  - `xbrl_facts(id uuid pk, cik → companies, taxonomy text, concept text, unit text, value numeric, period_start date null, period_end date, duration_days int null, fiscal_year int, fiscal_period text, form text, accession text, filed date, frame text null, unique(cik, taxonomy, concept, unit, period_start, period_end, accession))`, with an index on `(cik, concept, fiscal_year, fiscal_period)`
- **Mixed tables** (RLS `ENABLE` + `FORCE`):
  - `documents(id uuid pk, tenant_id uuid null → tenants on delete cascade, source_kind text check in ('filing','team_note'), filing_accession text null → filings on delete cascade, note_id uuid null → notes on delete cascade, title text, company_cik text null, fiscal_year int null, fiscal_period text null, form text null, filed_date date null, text text, content_hash bytea, parser_version text, created_at)`, with `unique(source_kind, filing_accession) where filing_accession is not null`
  - `chunks(id uuid pk, document_id → documents on delete cascade, tenant_id uuid null, strategy text check in ('fixed','section','section_tables'), ordinal int, kind text check in ('text','table','table_summary'), text text, embed_text text, char_start int, char_end int, section_key text null, table_id uuid null, company_cik text null, form text null, fiscal_year int null, fiscal_period text null, filed_date date null, source_kind text, embedding vector(384) not null, tsv tsvector generated always as (to_tsvector('english', text)) stored)`
    - Indexes: HNSW `(embedding vector_cosine_ops)`, GIN `(tsv)`, btree `(strategy, company_cik, fiscal_year)`, btree `(document_id)`
  - `notes(id uuid pk, tenant_id uuid not null, created_by uuid → users on delete cascade, title, filename, mime, company_cik text → companies, fiscal_year int null, status text check in ('pending','ready','failed'), pii_redactions int default 0, injection_flagged bool default false, injection_reasons jsonb default '[]', error text null, created_at)`
- **Policies** for `documents` and `chunks`. Each has two policies:
  - `FOR SELECT USING (tenant_id IS NULL OR tenant_id = app_tenant_id())`
  - `FOR INSERT, UPDATE, DELETE` with `USING/WITH CHECK (tenant_id IS NOT DISTINCT FROM app_tenant_id())`. So public rows can only be written in system context, and team rows only by that team.
- **`notes` policy:** `tenant_id = app_tenant_id()` for all operations.
- **Grants:**
  - `fa_app`:
    - `SELECT` on all corpus tables, `documents` and `chunks`
    - `SELECT, INSERT, DELETE` on `notes` (deleting a note cascades to its document and chunks)
  - `fa_worker`:
    - `SELECT, INSERT, UPDATE, DELETE` on all corpus tables, `documents` and `chunks`
    - `SELECT, UPDATE(status, pii_redactions, injection_flagged, injection_reasons, error)` on `notes`
    - `SELECT` on `tenants`
- **Produces:**
  - ORM models for the new tables (pgvector `Vector(384)`)
  - test fixture `worker_engine` / `worker_sessionmaker`

- [ ] **Step 1: Write the failing tests.**

```python
async def test_worker_role_unprivileged(owner_engine): ...               # rolsuper/rolbypassrls false
async def test_api_role_cannot_write_public_corpus(app_sessionmaker): ... # insert into companies/xbrl_facts → permission denied
async def test_public_chunk_visible_to_every_team_note_chunk_only_to_owner(
        worker_sessionmaker, app_sessionmaker, two_tenants): ...
    # worker inserts one public chunk (no ctx) and one team-A note chunk (ctx A)
    # ctx A sees both; ctx B sees only the public one; no ctx sees only the public one
async def test_team_cannot_write_public_rows(app_sessionmaker, two_tenants): ...  # ctx A insert documents tenant_id NULL → RLS violation
async def test_embedding_dimension_enforced(worker_sessionmaker): ...    # 383-dim vector → error
async def test_chunk_tsv_generated(worker_sessionmaker): ...             # tsv @@ to_tsquery('revenue') true
```

- [ ] **Step 2: Run.** Expected: FAIL. **Step 3: Implement.**
- [ ] **Step 4: Run.** Expected: PASS, and `test_every_table_has_forced_rls_except_allowlist` passes with the updated allowlist. Commit: `feat(db): corpus schema with fa_worker role and public/team chunk RLS`.

---

### Task 3: EDGAR client and filing listing

**Files:**
- Create: `sec/client.py`, `sec/submissions.py`, `tests/fixtures/sec/` (recorded), `Makefile` target `fetch-sec-fixtures`
- Test: `tests/unit/sec/test_client.py`, `tests/unit/sec/test_submissions.py`

**Interfaces:**
- **`EdgarClient(user_agent: str, rate_per_s: float, cache_dir: Path, *, transport=None, sleep=asyncio.sleep, clock=time.monotonic)`:**
  - `async get_json(url) -> Any`
  - `async get_bytes(url) -> bytes`
- **Behaviour:**
  - Token-bucket limiter shared across concurrent calls.
  - `User-Agent` header always set. `Accept-Encoding: gzip, deflate`.
  - Retry 429/5xx/timeouts up to 4 times with jittered backoff (reuse `llm.resilience.backoff_delay`).
  - 404 raises `SecNotFoundError`.
  - **Disk cache** keyed by sha256(url) under `cache_dir/sec/`. A cache hit makes no HTTP call. `get_json` for `submissions` and `company_tickers` honours a 24h TTL; filing documents and `companyfacts` never expire.
- **URL builders:**
  - `submissions_url(cik)` → `https://data.sec.gov/submissions/CIK{cik}.json`
  - `companyfacts_url(cik)` → `https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json`
  - `document_url(cik, accession, primary_doc)` → `https://www.sec.gov/Archives/edgar/data/{int(cik)}/{accession.replace("-","")}/{primary_doc}`
  - `TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"`
- **`FilingRef(accession, form, filing_date: date, report_date: date, primary_document, is_amendment)`**
- **`async list_filings(client, cik, forms: frozenset[str]) -> list[FilingRef]`:** merges `filings.recent` with **every page in `filings.files[]`**, filters by form, de-duplicates by accession, and sorts by `filing_date`.
- **Fixtures (recorded once by `make fetch-sec-fixtures`, owner's `SEC_USER_AGENT`):**
  - `company_tickers.json`, trimmed to the 32 tickers
  - submissions for AAPL and JPM, plus JPM's first older page; trimmed to forms in scope
  - `companyfacts` for AAPL, trimmed to the concepts in `concepts.yaml`
  - **primary documents (gzipped):** AAPL 10-K FY2024, AAPL 10-Q Q1 FY2025, WMT 10-K FY2024 (January FYE), JPM 10-Q Q3 2024

- [ ] **Step 1: Write the failing tests** (respx plus a fake clock).

```python
async def test_user_agent_sent_and_cache_hit_skips_http(tmp_path, respx_mock): ...
async def test_rate_limit_spaces_requests(): ...                # 11 calls at 5/s → ≥ 2.0s of fake-clock sleep
async def test_retries_429_then_succeeds(): ...
async def test_404_raises_not_found(): ...
async def test_submissions_follow_older_pages(respx_mock):       # Review Focus 1
    # recent has only 2023-2024; files[0] page holds 2022 10-K → list includes it, no dupes
async def test_list_filings_filters_forms_and_marks_amendments(): ...
```

- [ ] **Step 2: Run.** Expected: FAIL. **Step 3: Implement.** **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Owner action.** Run `make fetch-sec-fixtures`, then verify the fixture sizes (each gz ≤ 3 MB). Commit fixtures and code: `feat(sec): rate-limited cached EDGAR client and paginated filing listing`.

---

### Task 4: Fiscal calendar

**Files:**
- Create: `fiscal.py`
- Test: `tests/unit/test_fiscal.py` (hypothesis)

**Interfaces:**
- **`fiscal_year_for(period_end: date, fye: str /*"MMDD"*/) -> int`:** the fiscal year whose end is nearest to `period_end`, within a 52/53-week tolerance of **±10 days** around the nominal FYE. Example: FYE `0928` and end `2023-09-30` gives 2023; end `2024-12-28` gives 2025.
- **`fiscal_period_for(period_start: date | None, period_end: date, fye: str) -> tuple[int, str]`:**

  | Input | Result |
  |---|---|
  | `period_start` is `None` | `(fy_containing(period_end), "I")` |
  | duration 350–380 days | `(fiscal_year_for(end), "FY")` |
  | 80–100 days | `(fy, f"Q{n}")`, where `n` = quarter index counted from fiscal-year start by the end date (1–4) |
  | 170–190 days | `(fy, "H1")` |
  | 260–280 days | `(fy, "9M")` |
  | anything else | `ValueError` |

- **`filing_fiscal(dei_fy: int | None, dei_fp: str | None, report_date: date, form: str, fye: str) -> tuple[int, str]`:** prefers the filing's own DEI values (`DocumentFiscalYearFocus` / `DocumentFiscalPeriodFocus`, read in Task 6). Otherwise it computes from `report_date`: 10-K gives FY, 10-Q gives Q1–Q3.

- [ ] **Step 1: Write the failing tests.**

```python
@pytest.mark.parametrize("end,fye,fy", [(date(2023,9,30),"0928",2023), (date(2024,9,28),"0928",2024),
    (date(2024,12,28),"0928",2025), (date(2024,1,31),"0131",2024), (date(2023,9,3),"0831",2023),
    (date(2024,12,31),"1231",2024)])
def test_fiscal_year_examples(end, fye, fy): ...
@given(fye=fyes(), year=st.integers(2015, 2030), drift=st.integers(-10, 10))
def test_52_53_week_year_ends_map_to_same_fiscal_year(fye, year, drift):  # Review Focus 2
    assert fiscal_year_for(nominal_end(year, fye) + timedelta(days=drift), fye) == year
def test_quarters_and_ytd_labels(): ...    # AAPL Q1 FY2025 = 2024-09-29..2024-12-28 → (2025,"Q1"); 9M, H1, instant
def test_irregular_duration_raises(): ...
def test_dei_values_win_over_computed(): ...
```

- [ ] **Step 2: Run.** Expected: FAIL. **Step 3: Implement.** **Step 4: Run.** Expected: PASS. Commit: `feat(fiscal): fiscal year and period normalization with 52/53-week tolerance`.

---

### Task 5: XBRL facts and `FinancialFacts.lookup`

**Files:**
- Create: `xbrl/facts.py`
- Test: `tests/unit/test_xbrl_parse.py`, `tests/integration/test_facts_store.py`

**Interfaces:**
- **`parse_companyfacts(body: dict, company: Company) -> list[FactRow]`:**
  - Covers the `us-gaap` and `dei` taxonomies.
  - Each `FactRow` has: `cik`, `taxonomy`, `concept`, `unit`, `value: Decimal`, `period_start`, `period_end`, `duration_days`, `fiscal_year`, `fiscal_period` (computed with `fiscal_period_for`, **not** the filing-level `fy`/`fp` in the JSON), `form`, `accession`, `filed`, `frame`.
  - Facts with irregular durations are skipped and counted.
- **`async upsert_facts(sm_worker, rows) -> int`:** `INSERT … ON CONFLICT DO NOTHING` on the unique key; idempotent.
- **`FinancialFacts(sm, concepts: ConceptMap)`** with `async lookup(company: str /*ticker or cik*/, metric_or_concept: str, fiscal_year: int, fiscal_period: str, basis: Literal["as_reported","latest"] = "latest") -> FactRef | None`:
  - A metric resolves through `ConceptMap` in order; the first concept with a match wins.
  - Among rows for that exact period, `as_reported` takes the **earliest filed** and `latest` the **most recently filed**.
- **`FactRef`** (roadmap §2 contract) is a frozen dataclass: `fact_id, concept, company_cik, period_end, value, unit, filing_accession`, plus `fiscal_year, fiscal_period, filed`.

- [ ] **Step 1: Write the failing tests.**

```python
def test_parse_aapl_revenue_fy2024():   # fixture companyfacts
    rows = parse_companyfacts(load_fixture("companyfacts_aapl.json"), AAPL)
    fy24 = [r for r in rows if r.concept == "RevenueFromContractWithCustomerExcludingAssessedTax"
            and (r.fiscal_year, r.fiscal_period) == (2024, "FY")]
    assert {r.value for r in fy24} == {Decimal(391035000000)}
def test_fiscal_fields_come_from_period_not_filing(): ...   # prior-year comparative in FY2024 10-K is tagged FY2023
async def test_upsert_is_idempotent(worker_sessionmaker): ...
async def test_lookup_resolves_metric_via_concept_map(...): ...   # "revenue" → AAPL FY2024 FactRef
async def test_amendment_versions_facts(...):               # Review Focus 4
    # same period, original accn filed 2024-11-01 value 100, 10-K/A filed 2025-02-01 value 110
    # as_reported → 100 (orig accn); latest → 110 (amendment accn); both rows still present
async def test_lookup_missing_returns_none(...): ...
```

- [ ] **Step 2: Run.** Expected: FAIL. **Step 3: Implement.** **Step 4: Run.** Expected: PASS. Commit: `feat(xbrl): normalized, filing-versioned XBRL facts and FinancialFacts.lookup`.

---

### Task 6: HTML normalization and Item sections

**Files:**
- Create: `ingest/version.py`, `ingest/html.py`, `ingest/sections.py`
- Test: `tests/unit/ingest/test_html.py`, `tests/unit/ingest/test_sections.py` (golden, fixture filings)

**Interfaces:**
- **`normalize_html(raw: bytes) -> NormalizedDoc`:**
  - `text: str` (block-separated by `\n\n`)
  - `blocks: list[Block(kind: Literal["p","heading","table"], char_start, char_end, table_index: int | None, in_table: bool)]`
  - `tables: list[lxml.Element]` (in document order)
  - `dei: dict[str, str]` (`DocumentType`, `DocumentFiscalYearFocus`, `DocumentFiscalPeriodFocus`, `DocumentPeriodEndDate`, read from `ix:nonNumeric`)
  - **What it does:**
    - Drops `ix:header`, `script`, `style` and `display:none` elements.
    - Unwraps `ix:*` inline tags, keeping their text.
    - Normalizes whitespace and non-breaking spaces.
    - Each `<table>` becomes one `table` block whose text is a placeholder `[[TABLE n]]`; Task 7 renders it.
  - **Invariant:** `text[b.char_start:b.char_end]` equals the block text.
- **`detect_sections(doc: NormalizedDoc, form: str) -> list[Section(key, title, char_start, char_end, ordinal)]`:**
  - **Heading regex**, matched on short blocks (≤ 200 chars) that are **not inside a table**:
    - 10-K: `^\s*item\s+(\d{1,2}[a-c]?)\s*[.:\-–—]?\s*(.*)$` (case-insensitive)
    - 10-Q: also tracks `PART I` / `PART II` headings to build `I-2`-style keys
  - **TOC rule:** if the same key appears several times, the **last occurrence that's followed by at least 2,000 chars before the next heading** wins.
  - Sections run from their heading to the next accepted heading. Text before the first heading becomes `key="cover"`.
  - Keys outside the allowed set (Global Constraints) are ignored.

- [ ] **Step 1: Write the failing tests.**

```python
def test_offsets_invariant_on_fixture_filings(): ...        # every block slice matches; no ix:header text present
def test_dei_extracted_aapl_10k(): ...                       # DocumentFiscalYearFocus == "2024", fp "FY"
def test_aapl_10k_sections():
    keys = [s.key for s in detect_sections(doc("aapl_10k_fy2024"), "10-K")]
    assert keys[:1] == ["cover"] and {"1","1A","1C","5","7","7A","8","9A","15"} <= set(keys)
    assert len_of("1A") > 40_000 and len_of("7") > 15_000
def test_toc_entries_do_not_start_sections(): ...           # Review Focus 3: section "1A" starts after the TOC table
def test_10q_part_keys_jpm_and_aapl(): ...                   # "I-1","I-2","II-1A" present; ordered; non-overlapping
def test_sections_cover_text_without_overlap(): ...
```

- [ ] **Step 2: Run.** Expected: FAIL. **Step 3: Implement.** **Step 4: Run.** Expected: PASS. Commit: `feat(ingest): iXBRL-aware HTML normalization and Item section detection`.

---

### Task 7: Structured tables

**Files:**
- Create: `ingest/tables.py`
- Test: `tests/unit/ingest/test_tables.py` (hypothesis + golden)

**Interfaces:**
- **`parse_number(cell: str) -> Decimal | None`:**
  - `"(1,234)"` → `-1234`
  - `"1,234.5"` → `1234.5`
  - `"$"` / `""` → `None`
  - `"—"` / `"-"` / `"–"` → `Decimal(0)`
  - `"12%"` → `12`
  - text → `None`
- **`extract_table(el, context_text: str) -> ParsedTable`** with fields `caption: str | None`, `header: list[list[str]]`, `rows: list[TableRow(label: str, cells: list[Cell(raw: str, value: Decimal | None)])]`, `scale: int`, `unit: str | None`:
  - Expands colspans into a grid.
  - Merges `$` and `)`/`%` fragment cells into their number.
  - Drops empty spacer columns.
  - Header rows are the leading rows without numeric cells.
  - **Scale and unit** are detected from the table text plus the preceding 300 chars of `context_text`: "in millions" → 1_000_000, "in thousands" → 1_000, "in billions" → 1_000_000_000, otherwise 1. "except per share" is noted in `unit`.
  - Layout tables (fewer than 2 numeric cells) return a `ParsedTable` with `rows=[]` and are rendered as text.
- **`render_table(t: ParsedTable) -> str`:** a pipe-table with header and a `(scale: millions)` note. It's deterministic.
- **`table_summary(t, company: str, form: str, fiscal_year: int, section_key: str | None) -> str`:** a deterministic template: caption, row labels (first 15), column headers, scale. **No LLM.**

- [ ] **Step 1: Write the failing tests.**

```python
@pytest.mark.parametrize("raw,val", [("(1,234)",-1234),("1,234.5",Decimal("1234.5")),("—",0),("$",None),("n/a",None),("12%",12)])
def test_parse_number(raw, val): ...
@given(st.decimals(-10**12, 10**12, places=2, allow_nan=False))
def test_parse_number_roundtrips_formatted(d): ...           # format with commas/parentheses → parse == d
def test_aapl_income_statement_net_sales():
    t = find_table(doc("aapl_10k_fy2024"), row_label="Total net sales")
    assert t.scale == 1_000_000 and row(t, "Total net sales").cells[0].value == Decimal(391035)
def test_colspan_and_dollar_fragments_merge(): ...
def test_layout_table_has_no_rows(): ...
def test_render_and_summary_deterministic(): ...
```

- [ ] **Step 2: Run.** Expected: FAIL. **Step 3: Implement.** **Step 4: Run.** Expected: PASS. Commit: `feat(ingest): structured table extraction with scale detection`.

---

### Task 8: Chunking strategies

**Files:**
- Create: `ingest/chunking.py`
- Test: `tests/unit/ingest/test_chunking.py` (hypothesis)

**Interfaces:**
- **`ChunkDraft(strategy, ordinal, kind, text, embed_text, char_start, char_end, section_key, table_ordinal: int | None)`**
- **`chunk_document(doc: NormalizedDoc, sections, tables: list[ParsedTable], meta: DocMeta) -> list[ChunkDraft]`:** returns drafts for all three strategies. `DocMeta(company_ticker, form, fiscal_year, fiscal_period, title)`.

  | Strategy | How it splits | `embed_text` |
  |---|---|---|
  | `fixed` | Whitespace windows of **1,600 chars, 200 overlap** over the full text, with table placeholders replaced by `render_table` text | `== text` (naive baseline) |
  | `section` | Paragraph packing **inside each section** to ≤ 1,600 chars (a single paragraph over 1,600 is split on whitespace); **never crosses a section boundary**; tables inlined as rendered text | `f"[{ticker} {form} FY{fy} {fp} · Item {key} {title}]\n" + text` |
  | `section_tables` | Like `section`, but table placeholders are **removed** from text chunks. Each parsed table becomes `kind="table"` chunk(s) (rows split to ≤ 1,600 chars, header repeated) plus one `kind="table_summary"` chunk | Same header style |

- **Offsets:** `char_start`/`char_end` always point into `doc.text`. For table chunks they are the table block's span.

- [ ] **Step 1: Write the failing tests.**

```python
def test_all_three_strategies_present(): ...
@given(docs_with_sections())
def test_section_chunks_never_cross_sections(d): ...
@given(docs_with_sections())
def test_chunks_cover_all_text_and_respect_size(d): ...      # fixed + section: union of spans covers text; len ≤ 1600 (+header)
def test_section_tables_removes_tables_from_text_and_adds_table_chunks(): ...
def test_embed_text_header_format(): ...                       # "[AAPL 10-K FY2024 FY · Item 7 Management's ...]"
def test_deterministic(): ...                                  # same input → identical drafts
```

- [ ] **Step 2: Run.** Expected: FAIL. **Step 3: Implement.** **Step 4: Run.** Expected: PASS. Commit: `feat(ingest): fixed, section and section_tables chunking strategies`.

---

### Task 9: Embeddings

**Files:**
- Create: `ingest/embed.py`
- Test: `tests/unit/ingest/test_embed.py`, `tests/integration/test_fastembed_model.py` (marker `model`)

**Interfaces:**
- **`Embedder` protocol:** `dim: int`, `embed_documents(texts: Sequence[str]) -> list[list[float]]` and `embed_query(text: str) -> list[float]`.
- **`FastEmbedder(model_name, dim, cache_dir, batch_size=64)`:** fastembed `TextEmbedding`. `embed_query` uses `query_embed` (bge query prefix). On load it checks the model's output dim equals `dim`, else `ValueError`. CPU threads default to fastembed's.
- **`HashEmbedder(dim=384)`:** deterministic, normalized pseudo-embeddings from sha256 of tokens. Used by all non-`model` tests, never in production code paths. The module imports it only under `tests/`.
- **`get_embedder(settings) -> Embedder`:** returns a `FastEmbedder`, and fails if `embedding_dim != 384` (the column type).

- [ ] **Step 1: Write the failing tests.** Hash embedder: determinism, dim, unit norm. Model test (marker `model`, runs in CI with an HF cache): dim 384; cosine("revenue increased", "sales grew") > cosine("revenue increased", "the weather is cold").
- [ ] **Step 2: Run.** Expected: FAIL. **Step 3: Implement.** **Step 4: Run.** Expected: PASS. Add marker `model` to pytest config (included by default). Cache `~/.cache/fastembed` in CI. Commit: `feat(ingest): CPU embeddings via fastembed bge-small (384d)`.

---

### Task 10: Postgres job queue and worker runtime

**Files:**
- Create: `migrations/versions/0006_jobs.py`, `jobs/queue.py`, `jobs/worker.py`, `docs/adr/0004-postgres-job-queue.md`
- Modify: `docker-compose.yml` (`worker` service), `Makefile`
- Test: `tests/integration/test_jobs.py`

**Interfaces:**
- **Table `jobs`:** `id uuid pk, kind text, payload jsonb, status text check in ('queued','running','done','failed'), attempts int default 0, max_attempts int default 5, run_after timestamptz default now(), locked_by text null, lease_until timestamptz null, progress jsonb default '{}', error text null, idempotency_key text unique, tenant_id uuid null, requested_by uuid null, created_at, updated_at`.
  - RLS: `SELECT USING (tenant_id IS NULL OR tenant_id = app_tenant_id())`; `INSERT WITH CHECK (tenant_id IS NOT DISTINCT FROM app_tenant_id())`.
  - `fa_app` gets `SELECT, INSERT`. All other writes go through definer functions.
- **Definer functions** in schema `jobs` (owner-owned, pinned `search_path`, `EXECUTE` only for `fa_worker`):
  - `jobs.claim(p_worker text, p_kinds text[], p_lease_s int) RETURNS SETOF jobs`: `UPDATE … WHERE id = (SELECT id FROM jobs WHERE status='queued' AND run_after <= now() AND kind = ANY(p_kinds) ORDER BY created_at FOR UPDATE SKIP LOCKED LIMIT 1)`. Sets `running`, `attempts+1`, lease.
  - `jobs.heartbeat(p_id uuid, p_worker text, p_lease_s int, p_progress jsonb) RETURNS bool`: false if the lease was lost.
  - `jobs.complete(p_id, p_worker)` and `jobs.fail(p_id, p_worker, p_error text, p_retry_in_s int)`: re-queues if `attempts < max_attempts`, otherwise `failed`.
  - `jobs.release(p_id, p_worker)`: back to `queued` (graceful shutdown).
  - `jobs.reap() RETURNS int`: re-queues `running` jobs whose `lease_until < now()`.
- **`enqueue(sm, *, kind, payload, idempotency_key, tenant_id=None, requested_by=None) -> UUID`:** `ON CONFLICT (idempotency_key) DO NOTHING`, returning the existing id. Runs in the caller's tenant context.
- **`Worker(sm_worker, handlers: dict[str, Handler], *, worker_id, concurrency, lease_s, poll_s=1.0)`** with `async run(stop: asyncio.Event)`:
  - claim → run the handler, with a heartbeat every `lease_s/3` → complete, or fail with backoff `min(600, 30 * 2**attempts)`
  - Reaps once per minute.
  - On `stop`: stop claiming, give in-flight jobs `FA_WORKER_GRACE_S` (default 30) to finish, then release them.
  - `Handler = Callable[[JobContext], Awaitable[None]]`, where `JobContext(job_id, kind, payload, tenant_id, requested_by, progress: Callable[[dict], Awaitable[None]])`.
  - The handler runs **in the job's tenant context**, opened by the handler through `tenant_session(sm_worker, tenant_id=job.tenant_id, …)`.
- **CLI:** `python -m filing_analyst.jobs.worker` installs SIGTERM/SIGINT handlers that set `stop`.
- **Compose:** a `worker` service using the same image, `env_file` plus blanked owner credentials (like `api`), `stop_grace_period: 45s`, and `depends_on: migrate`.

- [ ] **Step 1: Write the failing tests.**

```python
async def test_enqueue_is_idempotent_by_key(...): ...
async def test_two_workers_never_claim_same_job(...): ...       # 20 jobs, 2 concurrent claimers → 20 distinct, no double
async def test_failure_requeues_with_backoff_then_fails_after_max(...): ...
async def test_expired_lease_is_reaped_and_reclaimed(...): ...
async def test_graceful_stop_releases_inflight(...): ...         # handler blocks; stop; grace 0.1s → job back to queued
async def test_api_role_cannot_claim_or_complete(app_sessionmaker): ...   # permission denied on jobs.claim
async def test_team_sees_own_and_public_jobs_only(...): ...
```

- [ ] **Step 2: Run.** Expected: FAIL. **Step 3: Implement.** Write ADR-0004: Postgres queue vs. Redis/Celery, SKIP LOCKED semantics, leases and reaping, why definer functions, limits (throughput is ample at this scale).
- [ ] **Step 4: Run.** Expected: PASS. Commit: `feat(jobs): postgres SKIP LOCKED job queue with leases and graceful worker`.

---

### Task 11: Filing ingestion pipeline

**Files:**
- Create: `ingest/store.py`, `ingest/pipeline.py`
- Test: `tests/integration/test_ingest_pipeline.py` (fixture filings, `HashEmbedder`, respx for EDGAR)

**Interfaces:**
- **`async write_document(sm_worker, doc_row, sections, tables, chunks_with_vectors) -> UUID`:**
  - **One transaction.**
  - If a document with the same `(source_kind, filing_accession)` exists **and** has the same `content_hash` **and** `parser_version`, it's a no-op that returns the existing id.
  - If the hash or version differs, it deletes the old document (cascade) and inserts the new one.
- **Handlers** (registered by kind):
  - **`ingest_company`** `{cik, fiscal_years?: list[int]}`: upserts the `companies` row, then `list_filings` filtered to corpus forms, with each filing's fiscal year computed (Task 4) and kept only when it falls in `payload.fiscal_years` (default `corpus.fiscal_years`). Enqueues `ingest_filing` per accession (key `f"filing:{accession}:{PARSER_VERSION}"`) and `load_xbrl` (key `f"xbrl:{cik}:{date.today().isoformat()}"`).
  - **`ingest_filing`** `{cik, accession, form, filing_date, report_date, primary_document, is_amendment}`:
    1. Fetch.
    2. `normalize_html`, then `filing_fiscal` (DEI first), `detect_sections`, `extract_table` for each table, and `chunk_document`.
    3. `embed_documents`, batched over all chunks' `embed_text`.
    4. Upsert the `filings` row and `write_document`.
    5. Report progress at each stage.
  - **`load_xbrl`** `{cik}`: fetch `companyfacts`, `parse_companyfacts`, `upsert_facts`.
- **Mapping:** `chunks.source_kind="filing"`, `tenant_id=NULL`. The chunk metadata copies the document's company, form, fiscal year, period and filed date.

- [ ] **Step 1: Write the failing tests.**

```python
async def test_ingest_filing_writes_doc_sections_tables_and_3_strategies(...): ...
    # AAPL 10-K fixture → 1 document, ≥15 sections, table with "Total net sales", chunks for all strategies,
    # every chunk has a 384-d embedding and company/fy metadata
async def test_reingest_same_filing_is_noop(...): ...           # chunk ids unchanged, counts unchanged
async def test_parser_version_bump_replaces_document(...): ...  # monkeypatch PARSER_VERSION → new doc id, old gone
async def test_rerun_after_crash_is_idempotent(...):            # Review Focus 5
    # handler raises after embedding (simulated crash) → nothing written (atomic);
    # job reaped and re-run → exactly 1 document, no duplicate chunks
async def test_ingest_company_enqueues_in_scope_filings_only(...): ...  # fiscal-year + form filter; amendments included
async def test_load_xbrl_idempotent(...): ...
```

- [ ] **Step 2: Run.** Expected: FAIL. **Step 3: Implement.** **Step 4: Run.** Expected: PASS. Commit: `feat(ingest): atomic, idempotent filing ingestion pipeline`.

---

### Task 12: Private notes pipeline

**Files:**
- Create: `notes/safety.py`, `notes/router.py`, `notes/pipeline.py`
- Modify: `api/app.py`
- Test: `tests/unit/test_note_safety.py`, `tests/integration/test_notes.py`

**Interfaces:**
- **`PiiRedactor.redact(text) -> tuple[str, int]`:** regex for email, phone (NANP + international), US SSN, and card numbers (Luhn-checked). Replaces each with `[REDACTED:<TYPE>]` and returns the count. **M6 swaps in a stronger implementation behind this interface.**
- **`InjectionScanner.scan(text) -> list[str]`:** heuristic reasons such as `ignore_instructions` ("ignore (all|any|the) (previous|prior|above) instructions"), `role_override` ("you are now", "act as"), `system_prompt` ("system prompt", "developer message"), `tool_injection` (text resembling tool calls / JSON function syntax), `exfiltration` ("send … to http").
- **`POST /api/v1/notes`** (multipart: `file`, `title`, `company` (ticker), `fiscal_year?`):
  - Accepts `text/plain`, `text/markdown`, `application/pdf` (pypdf text) up to **2 MB**.
  - Non-UTF-8 text, empty extracted text, an unknown company, or an oversize file returns 422 or 413 with the error shape.
  - Inserts `notes` (`pending`) and enqueues `ingest_note` in the caller's tenant context, with key `f"note:{note_id}"`. Returns 202 with `{id, status}`.
- **`POST /api/v1/notes/suggest-tags`** `{text}`: returns `{company: ticker | null, fiscal_year: int | null}`. Matches tickers and company names from `companies` and the most frequent `(FY)?20\d\d`. Deterministic.
- **`GET /api/v1/notes`** and **`GET /api/v1/notes/{id}`:** own team only. Status, `pii_redactions`, `injection_flagged`, `injection_reasons`.
- **`DELETE /api/v1/notes/{id}`:** deletes the note, its document and chunks (cascade). Returns 204, or 404 for another team's note.
- **Handler `ingest_note`:** runs in the note's tenant context.
  1. Load the extracted text: the upload is stored in `data/notes/<tenant>/<note_id>` and read by the worker, then the file is deleted after ingestion.
  2. Redact PII, then scan for injection. A flagged note is **still ingested**, with `injection_flagged=true` (spec §11.1).
  3. Write a `documents` row with `source_kind="team_note"`, `tenant_id`, company and fiscal year.
  4. Chunk with the `section` strategy only, over a single pseudo-section `note`, with header `[Team note · {ticker} FY{fy} · {title}]`. Also store the identical chunks under the `fixed` and `section_tables` strategy labels, so every strategy sees notes.
  5. Embed, write, and set the note to `ready` (or `failed` with the error).

- [ ] **Step 1: Write the failing tests.**

```python
def test_redacts_email_phone_ssn_luhn_cards_only(): ...       # non-Luhn 16-digit number untouched
def test_injection_reasons(): ...                               # planted phrases detected; ordinary finance text → []
async def test_upload_ingest_and_team_isolation(...):
    # team A uploads note → worker runs ingest_note → status ready, chunks tenant=A, source_kind team_note
    # ctx A search-visible; ctx B sees zero note chunks; B GET /notes/{id} → 404
async def test_flagged_note_is_ingested_and_flagged(...): ...
async def test_rejects_oversize_binary_and_unknown_company(...): ...
async def test_delete_note_removes_chunks(...): ...
async def test_suggest_tags(...): ...                           # "Apple's FY2024 services margin…" → AAPL, 2024
```

- [ ] **Step 2: Run.** Expected: FAIL. **Step 3: Implement.** The upload storage path is configurable under `FA_DATA_DIR`, and Compose mounts a `notes-data` volume shared by `api` and `worker`. **Step 4: Run.** Expected: PASS. Commit: `feat(notes): private note upload, safety hooks and tenant-scoped ingestion`.

---

### Task 13: Jobs API and demo seed with a corpus subset

**Files:**
- Create: `jobs/router.py`
- Modify: `scripts/seed.py`, `scripts/ingest.py`, `Makefile`, `README.md`
- Test: `tests/integration/test_jobs_api.py`, `tests/integration/test_seed.py` (extend)

**Interfaces:**
- **`GET /api/v1/jobs?kind=&status=&limit=50`** and **`GET /api/v1/jobs/{id}`:** returns `{id, kind, status, attempts, progress, error, created_at, updated_at}`. Visibility is own-team plus public (RLS). `payload` is never returned.
- **`python -m filing_analyst.scripts.ingest sample`:** enqueues `ingest_company` for **AAPL, JPM, WMT** with the fiscal-year scope narrowed to **FY2024 only** (payload `{"fiscal_years": [2024]}`), so a fresh clone is usable within minutes.
- **`python -m filing_analyst.scripts.ingest all`:** enqueues every company in the manifest at full scope.
- **`python -m filing_analyst.scripts.ingest status`:** prints job counts by kind and status.
- **Seed** adds demo notes:
  - northwind: 2 notes (AAPL, JPM), **one containing a planted injection**
  - contoso: 1 note (WMT)
  - Each is enqueued as `ingest_note` through the same code path as uploads.
- **Makefile:** `make up` also starts `worker` and runs `ingest sample`. New targets `make ingest-all` and `make ingest-status`.

- [ ] **Step 1: Write the failing tests.** Jobs API visibility (own + public, not another team's) and no `payload` leak. Seed idempotency including notes, with the planted note flagged after ingestion.
- [ ] **Step 2: Run.** Expected: FAIL. **Step 3: Implement.** **Step 4: Run.** Expected: PASS. Update the README quickstart (sample ingest, `make ingest-all`). Commit: `feat(ops): jobs API, sample-corpus seed and ingest CLI`.

---

### Task 14: Full corpus run, report and ADR

**Files:**
- Create: `docs/reports/m1-ingestion.md`, `docs/adr/0005-filing-parsing-and-fiscal-normalization.md`
- Modify: `README.md` (status)

- [ ] **Step 1: Run the full ingestion.** Run `make up && make ingest-all`, then poll `make ingest-status` until all jobs are `done` or `failed`. Expected: about 380 filings and 32 `load_xbrl` jobs; failures below 2%.
- [ ] **Step 2: Investigate every failed job** with superpowers:systematic-debugging. A parser bug gets a failing test from that filing's excerpt plus a fix (TDD). A filing that truly can't be parsed (for example, PDF-only exhibits) is recorded in the report.
- [ ] **Step 3: Prove idempotency on the real corpus.** Run `make ingest-all` again. Expected: every `ingest_filing` is a no-op, with document and chunk counts unchanged (`ingest status` before and after).
- [ ] **Step 4: Write the report:**
  - counts (companies, filings by form, documents, sections, tables, chunks per strategy, facts)
  - wall-clock and embedding throughput on CPU
  - failures and their reasons
  - storage size
  - section-detection coverage: the share of 10-Ks with all of 1A, 7, 8 detected
- [ ] **Step 5: Write ADR-0005:**
  - DEI-first fiscal periods with computed fallback and a ±10 day tolerance
  - facts versioned by filing (`as_reported` / `latest`)
  - TOC heuristic
  - deterministic table summaries (no LLM: quota and reproducibility)
  - embedding model choice (CPU speed, 384d), to be revisited with M2/M3 eval data
- [ ] **Step 6: Commit.** `docs: M1 ingestion report and parsing/fiscal ADR`.

---

## M1 exit checklist (roadmap M1 "Done when")

- [ ] The full corpus is ingested: report published, failures below 2%, each one explained.
- [ ] Re-running is a no-op, proved by test (Task 11) and on the real corpus (Task 14, Step 3).
- [ ] Parsing, fiscal and table property and golden tests pass.
- [ ] Job status is visible through the API. The worker shuts down gracefully.
- [ ] Notes are ingested into team-only chunks, and the planted injection is flagged.
- [ ] `make ci` is green, ADR-0004 and ADR-0005 are written, and the owner walkthrough is done.
