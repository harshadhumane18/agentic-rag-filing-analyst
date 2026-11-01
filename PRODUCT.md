# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users
- Financial analysts on small research teams (for example "Northwind Capital", "Contoso Research"). They ask multi-step questions about US public companies' SEC filings and their own team's private notes, during long working sessions.
- Team admins manage members and API keys, approve ingesting new companies, and run the human spot check of eval answers.
- **Equally important:** examiners and recruiters watching a 5–10 minute demo of this portfolio project. They must grasp within seconds that answers are verified and cited, and that teams are isolated. (Confirmed by the owner, 2026-10-28: "both equally".)

## Product Purpose
- A research assistant that answers questions over 10-K/10-Q text, tables, exact XBRL facts and team notes.
- Every figure in an answer is verified against its source and cited. When that isn't possible, it says so (abstains) instead of guessing.
- Success means an analyst trusts and reuses an answer because each claim opens the exact passage or fact behind it.

## Positioning
- **Verification is visible.** The agent's plan, tool calls, sandboxed calculations and claim-by-claim verification stream live.
- **Answers are built only from claims that passed verification.** Removed claims are shown as removed.
- **Each team's notes are isolated by database row-level security,** proven by adversarial tests.

## Operating Context
- Desktop browser, long sessions, often next to spreadsheets and filings.
- Demo context: a screen recording or a live walkthrough, so the first viewport of chat must show the mechanism.
- Answers arrive over SSE in 3–45 s, so the waiting state is a first-class screen.

## Capabilities and Constraints
- Next.js 15 App Router, TypeScript, Tailwind 4, TanStack Query.
- **Routes:**
  - `/login` (with a team picker for multi-team users)
  - `/chat/[id]`: conversations, ask box, live steps, answer with `[n]` citations, a source panel showing the passage or XBRL fact, an approval card for ingesting a company, a memory confirm card, and resume of interrupted runs
  - `/notes`: upload with suggested tags, list with PII/injection flags, approvals
  - `/memory`: list, add, delete
  - `/team`: members, API keys
  - `/review`: the 20-answer human spot check
- **Abstention reasons** need human copy: advice, out of scope, prompt injection, not in corpus, insufficient evidence, memory suggested, approval requested.
- **Accessibility:** keyboard operable, labelled regions, `aria-live` for streaming. The existing Vitest and Playwright tests rely on accessible names and roles; keep them stable.
- No paid services. No external fonts or CDNs required at runtime (self-hosted via `next/font` is fine).

## Brand Commitments
- Name: **Filing Analyst** (repository: agentic-rag-filing-analyst). No logo exists.
- **Voice:** plain, precise, honest about uncertainty. Never investment advice.

## Evidence on Hand
- **Real:** demo data from the seed and ingestion (32 companies, FY2022–2024 filings, XBRL facts, seeded team notes including one planted injection), plus the eval and security reports in `docs/reports/`.
- **Do not fabricate:** customer logos, testimonials or usage numbers.

## Product Principles
1. **Show the evidence, not the confidence.** Every number leads to its source in one click.
2. **Abstaining is a feature.** "I can't verify that" is presented as a deliberate, respectable outcome.
3. **Isolation is visible.** The current team is always obvious; private material is marked as such.
4. **The tool disappears into the task.** Familiar affordances, dense where the data needs it, calm while waiting.
