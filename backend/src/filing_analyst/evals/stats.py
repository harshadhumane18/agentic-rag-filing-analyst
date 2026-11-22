"""Paired statistics for comparing two eval runs (M12 12.4, ADR-0015).

Two runs over the same golden questions are compared question by question: the paired
bootstrap gives Δ with a 95% CI, McNemar's exact test gives p for right/wrong metrics, and the
minimum detectable Δ says how big a difference this n could have shown at all. Overlapping
per-run intervals no longer decide anything; they ignore that the questions are shared.
"""

import math
import random
from dataclasses import dataclass
from typing import Any

Z_ALPHA = 1.959964  # two-sided 5%
Z_POWER = 0.841621  # 80% power


@dataclass(frozen=True)
class Paired:
    delta: float  # mean(b - a)
    lo: float
    hi: float
    p: float


@dataclass(frozen=True)
class McNemar:
    b_only: int  # questions only B got right
    a_only: int
    p: float


@dataclass(frozen=True)
class Comparison:
    metric: str
    n: int
    a_value: float
    b_value: float
    delta: float
    lo: float
    hi: float
    p: float
    mde: float | None  # binary metrics only

    @property
    def verdict(self) -> str:
        if self.lo > 0:
            return "B better"
        if self.hi < 0:
            return "B worse"
        if self.mde is not None and abs(self.delta) < self.mde:
            return "not detectable at this n"
        return "no significant difference"


def paired_bootstrap(a: list[float], b: list[float], iters: int = 10_000, seed: int = 0) -> Paired:
    """Percentile CI of mean(b - a) over resampled questions; p is twice the smaller tail
    (at least 1/iters)."""
    if len(a) != len(b) or not a:
        raise ValueError("paired samples must be non-empty and the same length")
    diffs = [y - x for x, y in zip(a, b, strict=True)]
    delta = sum(diffs) / len(diffs)
    if all(d == 0 for d in diffs):
        return Paired(0.0, 0.0, 0.0, 1.0)
    rng = random.Random(seed)  # noqa: S311 - reproducible resampling, not security
    n = len(diffs)
    means = sorted(sum(diffs[rng.randrange(n)] for _ in range(n)) / n for _ in range(iters))
    lo, hi = means[int(0.025 * iters)], means[min(iters - 1, int(0.975 * iters))]
    below = sum(m <= 0 for m in means) / iters
    above = sum(m >= 0 for m in means) / iters
    p = max(1 / iters, min(1.0, 2 * min(below, above)))
    return Paired(delta, lo, hi, p)


def mcnemar(a: list[bool], b: list[bool]) -> McNemar:
    """Exact two-sided McNemar: a binomial test on the questions where the runs disagree."""
    b_only = sum(1 for x, y in zip(a, b, strict=True) if y and not x)
    a_only = sum(1 for x, y in zip(a, b, strict=True) if x and not y)
    n = b_only + a_only
    if n == 0:
        return McNemar(0, 0, 1.0)
    k = min(b_only, a_only)
    tail = sum(math.comb(n, i) for i in range(k + 1)) / 2**n
    return McNemar(b_only, a_only, min(1.0, 2 * tail))


def min_detectable_delta(n: int, p: float, alpha: float = 0.05, power: float = 0.8) -> float:
    """The smallest difference in a rate near `p` that n paired questions detect with 80%
    power. Normal approximation that ignores the pairing's correlation, so it is conservative:
    pairing only makes real tests sharper. Defaults only (alpha 5%, power 80%)."""
    if alpha != 0.05 or power != 0.8:
        raise ValueError("only alpha=0.05, power=0.8 are tabulated")
    p = min(max(p, 0.01), 0.99)
    return (Z_ALPHA + Z_POWER) * math.sqrt(2 * p * (1 - p) / max(n, 1))


def _value(v: Any) -> float | None:
    if v is None:
        return None
    if isinstance(v, bool):
        return 1.0 if v else 0.0
    if isinstance(v, int | float):
        return float(v)
    return None


def compare_rows(
    a: dict[str, dict[str, Any]], b: dict[str, dict[str, Any]], metric: str, seed: int = 0
) -> Comparison | None:
    """Compare `metric` over the questions both runs scored (rows keyed by question id)."""
    xs, ys = [], []
    for qid in sorted(a.keys() & b.keys()):
        x, y = _value(a[qid].get(metric)), _value(b[qid].get(metric))
        if x is not None and y is not None:
            xs.append(x)
            ys.append(y)
    if not xs:
        return None
    boot = paired_bootstrap(xs, ys, seed=seed)
    binary = all(v in (0.0, 1.0) for v in xs + ys)
    a_value, b_value = sum(xs) / len(xs), sum(ys) / len(ys)
    p = mcnemar([x == 1 for x in xs], [y == 1 for y in ys]).p if binary else boot.p
    return Comparison(
        metric,
        len(xs),
        a_value,
        b_value,
        b_value - a_value,
        boot.lo,
        boot.hi,
        p,
        min_detectable_delta(len(xs), a_value) if binary else None,
    )


def render_comparison(rows: list[Comparison], a_label: str, b_label: str) -> str:
    lines = [
        f"| Metric | n | {a_label} | {b_label} | Δ | 95% paired CI | p | MDE | Reading |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for c in rows:
        mde = f"{c.mde:.2f}" if c.mde is not None else "—"
        lines.append(
            f"| {c.metric} | {c.n} | {c.a_value:.2f} | {c.b_value:.2f} | {c.delta:+.2f} | "
            f"[{c.lo:+.2f}, {c.hi:+.2f}] | {c.p:.3f} | {mde} | {c.verdict} |"
        )
    return "\n".join(lines) + "\n"
