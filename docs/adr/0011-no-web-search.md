# ADR-0011: No web search; uncovered companies go through approved ingestion

**Status:** Accepted (2026-10-27)

## Context
A research assistant could browse the web, but:
- every claim here must be verifiable against a primary source (SEC filings, XBRL)
- web pages are a major prompt-injection channel
- a free-tier budget can't absorb open-ended browsing

## Decision
- **No general web search tool.** The tool allowlist is five tools:
  - `search_documents`
  - `get_financial_fact`
  - `calculate`
  - `compare_sections`
  - `ingest_company`
- **For a company outside the corpus,** the agent checks coverage first and never answers from guesswork:
  - **A valid SEC registrant** gets a proposal to ingest it (`ingest_company`), which needs human approval:
    - an admin approves inline
    - an analyst's request goes to the team admin
    - eval mode auto-rejects
  - **An unknown name** gets an abstention.
- **Approved ingestion is a public job keyed by company,** so different teams asking for the same company share one job.

## Consequences
- **Answers are only as current as the ingested filings.** The ingestion path is the way to extend coverage, deliberately and with an audit trail.
- **The prompt-injection surface is the corpus and team notes only.** Both are passed to the LLM as untrusted data and scanned at upload. M6 measures that surface.
