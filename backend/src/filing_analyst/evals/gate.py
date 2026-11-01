"""Smoke regression gate: compare a run's summary with the committed baseline."""

from typing import Any

EPS = 1e-9


def gate_failures(baseline: dict[str, Any], current: dict[str, Any]) -> list[str]:
    """A metric fails if it drops by more than one question's worth (1/n); any leak fails."""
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
    return fails
