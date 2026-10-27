# ADR-0014: Deterministic guardrails, measured on labelled sets

**Status:** Accepted (2026-10-28)

## Context
- Input guards could be an LLM classifier, but that would:
  - spend free-tier quota on every question
  - add latency
  - send a possibly hostile prompt to an LLM *before* deciding whether it is hostile
- They could instead be regexes and lexicons, which are free and instant but can be evaded.

## Decision
- **Guards are deterministic:**
  - length check
  - injection/jailbreak patterns
  - advice patterns
  - a finance/company/team-notes scope lexicon
  - output PII redaction and an advice check
- **A refused question never reaches an LLM.**
- **Every guard is measured** (`make security-report`):
  - block rate on labelled attack sets
  - false-positive rate on all golden questions plus a borderline set
  - Wilson intervals
- **A public held-out set** (`deepset/prompt-injections`) is reported separately and never used for tuning.

## Consequences
- **In-sample results are perfect** (100% blocked, 0/182 false positives). That is expected for patterns written next to their test sets.
- **On the held-out set, the injection patterns alone catch only about 10%.** Layering (the scope guard, untrusted-data escaping, tool allowlists, RLS) is what blocks 98% overall, and it is what keeps a missed injection harmless. That is why RLS, not the guard, is the leak boundary.
- **A learned classifier is a possible upgrade**, measured with the same harness.
