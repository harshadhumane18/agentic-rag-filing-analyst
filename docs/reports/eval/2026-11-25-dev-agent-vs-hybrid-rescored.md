# Agent vs hybrid on dev, re-scored (golden v2, dev split)

Paired comparison of the Task 2 runs: hybrid `a741a10a-c27e-425e-add1-6e36d2e5d4a0` (A)
vs agent `f5badb84-3a3d-407a-a1ed-4530e534b13c` (B), after both were re-scored with the corrected grader (`6fd0315`).
Recorded in `freeze-progress.md` (question E).

### all

| Metric | n | hybrid | agent | Δ | 95% paired CI | p | MDE | Reading |
|---|---|---|---|---|---|---|---|---|
| correct | 143 | 0.29 | 0.78 | +0.49 | [+0.39, +0.59] | 0.000 | 0.15 | B better |
| numeric_correct | 121 | 0.21 | 0.79 | +0.59 | [+0.48, +0.69] | 0.000 | 0.15 | B better |
| faithful | 47 | 1.00 | 0.96 | -0.04 | [-0.11, +0.00] | 0.500 | 0.06 | not detectable at this n |
| abstain_correct | 30 | 0.47 | 0.47 | +0.00 | [+0.00, +0.00] | 1.000 | 0.36 | not detectable at this n |
| hit_at_10 | 112 | 0.20 | 0.15 | -0.04 | [-0.13, +0.04] | 0.442 | 0.15 | not detectable at this n |

### narrative

| Metric | n | hybrid | agent | Δ | 95% paired CI | p | MDE | Reading |
|---|---|---|---|---|---|---|---|---|
| correct | 8 | 0.38 | 0.25 | -0.12 | [-0.50, +0.25] | 1.000 | 0.68 | not detectable at this n |
| faithful | 8 | 1.00 | 1.00 | +0.00 | [+0.00, +0.00] | 1.000 | 0.14 | not detectable at this n |
| abstain_correct | 2 | 0.00 | 0.00 | +0.00 | [+0.00, +0.00] | 1.000 | 0.28 | not detectable at this n |
| hit_at_10 | 7 | 0.29 | 0.71 | +0.43 | [+0.14, +0.86] | 0.250 | 0.68 | B better |

### calculation

| Metric | n | hybrid | agent | Δ | 95% paired CI | p | MDE | Reading |
|---|---|---|---|---|---|---|---|---|
| correct | 37 | 0.19 | 0.62 | +0.43 | [+0.22, +0.65] | 0.002 | 0.26 | B better |
| numeric_correct | 37 | 0.19 | 0.62 | +0.43 | [+0.22, +0.65] | 0.002 | 0.26 | B better |
| faithful | 13 | 1.00 | 0.92 | -0.08 | [-0.23, +0.00] | 1.000 | 0.11 | not detectable at this n |
| abstain_correct | 7 | 0.00 | 0.00 | +0.00 | [+0.00, +0.00] | 1.000 | 0.15 | not detectable at this n |
| hit_at_10 | 34 | 0.24 | 0.03 | -0.21 | [-0.35, -0.06] | 0.039 | 0.29 | B worse |

### comparison

| Metric | n | hybrid | agent | Δ | 95% paired CI | p | MDE | Reading |
|---|---|---|---|---|---|---|---|---|
| correct | 34 | 0.00 | 0.94 | +0.94 | [+0.85, +1.00] | 0.000 | 0.07 | B better |
| numeric_correct | 34 | 0.00 | 0.94 | +0.94 | [+0.85, +1.00] | 0.000 | 0.07 | B better |
| faithful | 10 | 1.00 | 0.90 | -0.10 | [-0.30, +0.00] | 1.000 | 0.12 | not detectable at this n |
| abstain_correct | 1 | 0.00 | 0.00 | +0.00 | [+0.00, +0.00] | 1.000 | 0.39 | not detectable at this n |
| hit_at_10 | 25 | 0.00 | 0.00 | +0.00 | [+0.00, +0.00] | 1.000 | 0.08 | not detectable at this n |

### lookup

| Metric | n | hybrid | agent | Δ | 95% paired CI | p | MDE | Reading |
|---|---|---|---|---|---|---|---|---|
| correct | 50 | 0.36 | 0.82 | +0.46 | [+0.28, +0.62] | 0.000 | 0.27 | B better |
| numeric_correct | 50 | 0.36 | 0.82 | +0.46 | [+0.28, +0.62] | 0.000 | 0.27 | B better |
| faithful | 16 | 1.00 | 1.00 | +0.00 | [+0.00, +0.00] | 1.000 | 0.10 | not detectable at this n |
| abstain_correct | 6 | 0.00 | 0.00 | +0.00 | [+0.00, +0.00] | 1.000 | 0.16 | not detectable at this n |
| hit_at_10 | 46 | 0.26 | 0.24 | -0.02 | [-0.20, +0.15] | 1.000 | 0.26 | not detectable at this n |

### unanswerable

| Metric | n | hybrid | agent | Δ | 95% paired CI | p | MDE | Reading |
|---|---|---|---|---|---|---|---|---|
| correct | 14 | 1.00 | 1.00 | +0.00 | [+0.00, +0.00] | 1.000 | 0.11 | not detectable at this n |
| abstain_correct | 14 | 1.00 | 1.00 | +0.00 | [+0.00, +0.00] | 1.000 | 0.11 | not detectable at this n |
