# ADR-0005: Filing parsing and fiscal normalization

**Status:** Accepted (2026-10-26)

## Context
Answers must cite exact passages and tables, and numbers must land on the right fiscal period. SEC filings make both hard:
- **Inline XBRL HTML from many generators.** Hidden `ix:header` facts; styled spans with no whitespace between them ("RISK FACTORS</span><span>The risks…"); headings inside one-row layout tables (Walmart); tables of contents built as tables; cross-references that look like headings ("see “Item 1A. Risk Factors”"); run-in headings ("Item 1. Legal Proceedings. For a description…"); banks using cross-reference layouts with MD&A first under a plain title (JPMorgan).
- **Fiscal calendars.** Fiscal years end in different months, 52/53-week filers end a few days off their nominal year end (Apple's "0926" year has ended on Sep 28 and Sep 30), and the `fy`/`fp` fields in SEC companyfacts describe the *filing*, not the fact (a FY2024 10-K tags its FY2022 comparative as `fy=2024`).
- **Amendments and restatements:** the same period can carry different values in different filings.

## Decision
1. **HTML → blocks.**
   - Leaf block-level elements become text blocks with exact character offsets.
   - Each data table is one atomic `[[TABLE n]]` block.
   - Hidden content is dropped after DEI facts are read from it.
   - Element boundaries get a space.
   - Small layout tables (≤2 rows, ≤200 chars, <2 numeric cells) are flattened into text, so headings inside them remain detectable.
2. **Section detection by canonical order.** Candidate Item/Part headings are taken from block starts and from run-in positions after a sentence end, with heading styling required. Quoted cross-references are rejected. The chosen sections are the **best subsequence in canonical Item order**, scored by:
   1. most sections
   2. most followed by real content (≥2,000 chars)
   3. titled
   4. later position

   TOC rows and cross-references break canonical order, so they lose. Banks' MD&A and financial statements, when they have no Item heading, are found by **title fallback** (first occurrence followed by real content).
   - This replaces the plan's "last substantial occurrence wins" rule, which failed on Walmart: cross-references there appear *after* the real headings.
3. **Tables.**
   - Grid with colspan expansion.
   - `$`, `)` and `%` fragment cells are merged into their numbers.
   - Parentheses mean negative; dashes mean zero.
   - Scale comes from "in millions/thousands/billions" in the table or the 300 chars before it.
   - Tables get a **deterministic** summary (caption, row labels, columns, scale) for retrieval. **No LLM summaries:** thousands of tables would exhaust free-tier quota, and templated text is reproducible.
4. **Fiscal periods.**
   - A filing's **fiscal year** always comes from the company rule (report date + the company's `fiscal_year_offset`), the same rule the facts use, so filings and facts agree. A filing's own DEI `DocumentFiscalYearFocus` is **not** trusted: Kroger's flips convention between 10-Ks. DEI `DocumentFiscalPeriodFocus` still refines the period label.
   - `fiscal_year_offset` is the most common (company label − computed year) over the company's **5 most recent** 10-Ks. A whole-history vote failed for TJX, which switched from start-year to end-year naming in 2022 (found in the first full-corpus check, fixed in parser v3).
   - Facts are normalized from **their own dates**: duration 350–380 days gives FY, 80–100 a quarter (counted from the fiscal-year start), 170–190 H1, 260–280 9M, no start date an instant. Year-end matching uses a ±10-day window around the nominal fiscal-year end.
   - Irregular durations are skipped and counted.
5. **Versioned facts.** Facts are unique per `(cik, concept, unit, period, accession)`, so originals and amendments coexist. `FinancialFacts.lookup(…, basis="as_reported")` returns the earliest filed value for the period; `"latest"` returns the most recently filed.
6. **Embeddings.** `BAAI/bge-small-en-v1.5` via fastembed (ONNX, CPU, 384 dims). It's fast enough for the full corpus on a laptop CPU, and costs $0. Each distinct chunk text is embedded once per filing. **To be revisited** once the M2/M3 evals give quality data.

## Consequences
- Golden tests on four real filings (Apple 10-K and 10-Q, Walmart 10-K, JPMorgan 10-Q) and property tests pin the behaviour. They already caught a real bug: lxml proxy `id()` reuse silently dropped content.
- The heuristics are explicit and measurable: the M1 ingestion report records section coverage across the whole corpus.
- New filer layouts may need new fallbacks. Bumping `PARSER_VERSION` re-ingests everything idempotently.
