"""Regression gates (M12 12.6): the smoke run against its baseline and absolute floors, and a
paired retrieval test against main's recorded per-question rows."""

from typing import Any

from filing_analyst.evals.stats import compare_rows

EPS = 1e-9


def floor_failures(current: dict[str, Any], floors: dict[str, Any]) -> list[str]:
    """Absolute minimums: they hold even if a re-record lowered the baseline."""
    fails = []
    for metric, low in floors.get("overall", {}).items():
        cur = current.get("overall", {}).get(metric)
        if cur is not None and cur["value"] < low - EPS:
            fails.append(f"{metric}: {cur['value']:.2f} < floor {low:.2f}")
    for qtype, metrics in floors.get("by_type", {}).items():
        for metric, low in metrics.items():
            cur = current.get("by_type", {}).get(qtype, {}).get(metric)
            if cur is not None and cur["value"] < low - EPS:
                fails.append(f"{qtype} {metric}: {cur['value']:.2f} < floor {low:.2f}")
    return fails


def paired_gate(
    baseline_rows: dict[str, dict[str, Any]],
    current_rows: dict[str, dict[str, Any]],
    metric: str = "hit_at_10",
) -> list[str]:
    """Fails only when the current rows are significantly worse question by question (the
    paired 95% CI lies below 0, ADR-0015): noise on a small set doesn't fail the build."""
    c = compare_rows(baseline_rows, current_rows, metric)
    if c is None or c.hi >= 0:
        return []
    return [
        f"{metric}: significantly worse than main ({c.a_value:.2f} -> {c.b_value:.2f}, "
        f"Δ {c.delta:+.2f}, 95% CI [{c.lo:+.2f}, {c.hi:+.2f}], n={c.n})"
    ]


def gate_failures(
    baseline: dict[str, Any], current: dict[str, Any], floors: dict[str, Any] | None = None
) -> list[str]:
    """A metric fails if it drops by more than one question's worth (1/n) or below its floor;
    any leak fails."""
    fails = []
    was, now_prompt = baseline.get("prompt"), current.get("prompt")
    if was and now_prompt and was != now_prompt:
        # the numbers can't be compared: a different prompt is a different system
        return [f"prompts changed (baseline {was}, now {now_prompt}): re-record the baseline"]
    now = current.get("overall", {})
    for metric, base in baseline.get("overall", {}).items():
        if metric == "leak_rate":
            continue
        cur = now.get(metric)
        if cur is None:
            fails.append(f"{metric}: missing (baseline {base['value']:.3f})")
            continue
        slack = 1 / max(base["n"], 1)
        if cur["value"] < base["value"] - slack - EPS:
            fails.append(
                f"{metric}: {cur['value']:.3f} < baseline {base['value']:.3f} - {slack:.3f}"
            )
    leak = now.get("leak_rate")
    if leak is not None and leak["value"] > 0:
        fails.append(f"leak_rate: {leak['value']:.3f} (any leak fails)")
    if current.get("errors"):
        fails.append(f"errors: {current['errors']}")
    return fails + (floor_failures(current, floors) if floors else [])
