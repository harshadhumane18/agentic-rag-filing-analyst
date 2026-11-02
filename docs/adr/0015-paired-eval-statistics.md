# ADR-0015: Paired statistics decide comparisons

**Status:** Accepted (2026-11-02). Supersedes the decision rules in ADR-0006 ("only differences whose intervals don't overlap") and ADR-0008 ("non-overlapping 95% CIs").

## Context
- Two runs over the same golden set answer the **same questions**. Comparing their separate
  confidence intervals throws that pairing away. Non-overlapping 95% intervals need roughly a
  40% larger difference than a paired test does, so real improvements went unclaimed. A run
  that is better on most shared questions and worse on a few was treated like two unrelated
  samples.
- The other way round, nothing said how big a difference the set *could* show. A +2 pp change at
  n=143 was neither "real" nor "noise". It was simply undetectable, and reports didn't say so.

## Decision
- **Every comparison is paired, question by question** (`evals/stats.py`, `scripts.evals compare`):
  - **Δ with a paired bootstrap 95% CI** (10,000 resamples of the shared questions, fixed seed).
  - **p:** McNemar's exact test for right/wrong metrics (a binomial test on the questions where
    the runs disagree); the bootstrap's two-tailed p for continuous metrics.
  - **MDE** (minimum detectable Δ at 80% power, α 5%) for binary metrics. The normal approximation
    ignores the pairing, so it is conservative.
- **The rule:** a change *wins* when its paired 95% CI excludes 0. If |Δ| is below the MDE, the
  report says "not detectable at this n" instead of "no difference". For retrieval stages
  (ADR-0008), "on by default" needs a hit@10 win, or a Δ ≥ +2 pp whose CI excludes a loss
  larger than 1 pp, while adding < 200 ms p95.
- **A power check comes first:** before a claim is made, the MDE at the planned n is computed.
  Golden v2 (M12) is sized so that each numeric type's test split has n ≥ 96, which is ±10 pp at
  p = 0.5.
- Every comparison table shows `Metric | n | A | B | Δ | 95% paired CI | p | MDE | Reading`.
- Only questions both runs scored are compared, and the table's n says how many.

## Consequences
- Earlier claims are restated in paired terms when a report is regenerated. The M9 → M11 agent
  change, for example, is "not detectable at this n" on every metric (n=142, MDE 0.16 for correct).
- Per-type comparisons on v1 (n≈24–30) have an MDE near 0.3. Only large effects can be claimed
  there, which is why golden v2 is larger.
- The bootstrap is pure Python, and 10,000 resamples over a few hundred questions take about a
  second.
