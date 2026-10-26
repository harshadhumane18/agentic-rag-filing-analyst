# M1 ingestion report

Full-corpus run of the M1 pipeline (SEC filings → sections, tables and chunks; XBRL facts), parser version 3, completed 2026-10-26.

## Scope

- **32 companies:** 8 each in big tech, banks, retail and energy.
- **Fiscal years 2022–2024**, using each company's own fiscal-year naming.
- **Forms:** 10-K and 10-Q, including amendments.
- **Chunking:** all 3 strategies (`fixed`, `section`, `section_tables`) for big tech, so M3 can compare them. Every other sector gets `section_tables` only.

## Counts

| | |
|---|---|
| Companies | 32 |
| Filings | 392: 99 annual (97 10-K, 2 10-K/A) and 293 quarterly (289 10-Q, 4 10-Q/A) |
| Sections | 4,743 |
| Tables (structured) | 31,058 |
| XBRL facts | 977,306 |
| Filing chunks | 175,525 |
| Team-note chunks | 9 (3 demo notes × 3 strategies) |
| Database size | 2.15 GB |

The 392 filings are the 388 in scope plus 4 TJX filings for fiscal 2025, left over from the run before the TJX fix (see Failures and fixes). They are correctly labelled 2025 and processed by parser v3, so they are harmless extra data.

**Chunks per sector and strategy:**

| Sector | Strategy | Chunks | Avg chars |
|---|---|---:|---:|
| banks | section_tables | 70,384 | 1,015 |
| big_tech | fixed | 16,509 | 1,591 |
| big_tech | section | 18,747 | 1,228 |
| big_tech | section_tables | 26,399 | 958 |
| energy | section_tables | 25,596 | 955 |
| retail | section_tables | 17,890 | 942 |

Banks produce the most chunks per filing because their filings are long and table-heavy (JPM and Citi each have more than 12,000 chunks).

## Throughput

Embedding uses bge-small-en-v1.5 (384 dimensions, ONNX via fastembed), measured inside the worker container on 2,000 chunks of about 1,500 characters:

| Device | Chunks/s |
|---|---:|
| CPU, 8 threads | 16 |
| GPU, RTX 4050 laptop (`make up-gpu`) | 656 |

**Wall-clock:**
- **CPU only:** about 30 filings per hour, while sharing the CPU with test runs. At that rate the full corpus is a multi-hour job.
- **GPU, 4 concurrent jobs:** the full 388-filing re-ingest took **37 minutes**.
- **No-op recheck of every filing:** 31 seconds. Each filing hashes its cached HTML, matches the stored document, and skips parsing and embedding.

GPU support is opt-in. CPU stays the default so CI and machines without a GPU work unchanged. With `FA_EMBEDDING_DEVICE=cuda`, the worker refuses to start if onnxruntime would quietly fall back to the CPU.

## Failures and fixes

**Final run:** 0 failed jobs. 32/32 `ingest_company`, 388/388 `ingest_filing`, 32/32 `load_xbrl`.

Problems found on real data, each fixed with a test:

1. **XOM had no filings.** The ticker moved to a new filer CIK. Fixed with `cik_overrides` in the manifest, a completeness check that fails `ingest_company` when a fiscal year has no 10-K, and code that drops a stale company row that nothing references.
2. **Retailers' fiscal years were off by one.** January-year-end retailers name years differently (Home Depot's "fiscal 2023" ends January 2024). Fixed with a per-company `fiscal_year_offset` derived from the company's own XBRL.
3. **Filings and XBRL facts disagreed for TJX and Kroger** (found in this run's verification):
   - **TJX** switched from start-year to end-year naming in 2022. Its older years outvoted the current convention when the offset was a majority vote over full history.
   - **Kroger's** filing-level fiscal-year tags flip between 10-Ks.
   - **Fix (parser v3):**
     - The offset now uses the 5 most recent 10-Ks.
     - Filing years use the same report-date + offset rule as facts, instead of trusting each filing's own year tag.
     - Fact reloads relabel existing rows.

**Verification after the fix:**

| Check | Agree | Disagree | No matching facts |
|---|---:|---:|---:|
| 10-K fiscal year vs its own FY facts (98 annual filings) | 97 | 0 | 1 (GS 10-K/A, an amendment without financial statements) |
| 10-Q fiscal year and quarter vs its own quarterly facts (290 quarterly filings) | 286 | 0 | 4 (amendments without quarterly statements) |

## Section-detection coverage

- **10-K (97):** 94 (96.9%) have Risk Factors (1A), MD&A (7) and Financial Statements (8) all detected.
- **10-Q (293):** all have sections, 9.0 on average (Part I Items 1–4, Part II Items 1–6).
- **10-K/A (2):** amendments that only update Part III, so no Item 1A/7/8 is expected.

**Known limitation: Citigroup.** All 3 Citi 10-Ks are missing Item 8. Citi files its 10-K as an annual report with a cross-reference index, and its financial statements carry no "Item 8" heading. The text is still ingested and searchable, and Citi's numbers come from XBRL facts. A Citi-specific layout rule is deferred.
