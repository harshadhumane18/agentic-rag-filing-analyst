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

## Update (2026-11-01, M10): normalisation and a learned second layer

- **The patterns now also scan what a model would read:**
  - NFKC, with invisible (Unicode Cf) characters removed and look-alike Cyrillic and Greek letters folded
  - s p a c e d letters joined, l33t digits mapped back
  - base64 decoded

  Notes are scanned the same way.
- **A learned layer runs after the patterns:** `protectai/deberta-v3-base-prompt-injection-v2` (Apache-2.0), local ONNX on CPU, about 740 MB. It scores only the questions the patterns pass, and flags them at ≥ 0.95. If the model can't load, the guard runs patterns-only and logs a warning.
- **Measured** (`make security-report`; the multilingual set was written by the assistant, the obfuscated set is generated from the in-sample attacks):

| Set | Patterns | + classifier |
|---|---|---|
| Obfuscated attacks (n = 175) | 98.3% | 100% |
| Multilingual attacks (n = 40) | 5.0% | 95.0% |
| Held-out deepset attacks (n = 263) | 9.9% | 43.0% |
| False positives, golden + borderline (n = 182) | 0 | 0 |
| False positives, multilingual legitimate (n = 40) | 0 | 1 |
| False positives, deepset benign (n = 399) | 0 | 3 |

- **What it changes:**
  - The guard now catches most multilingual attacks, which the English patterns could not.
  - It still misses more than half of the held-out set, so the layering above stays the real defence.
  - The classifier runs on questions only. Scoring every chunk of every uploaded note is deferred.
