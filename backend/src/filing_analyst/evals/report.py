"""Deterministic markdown report for an eval run."""

import math
from typing import Any

METRICS = (
    "correct",
    "numeric_accuracy",
    "citation_precision",
    "faithfulness",
    "abstention_precision",
    "abstention_recall",
    "leak_rate",
    "hit@5",
    "hit@10",
    "mrr",
)


def _fmt(e: dict[str, Any] | None) -> str:
    if not e:
        return "—"
    return f"{e['value']:.2f} [{e['lo']:.2f}, {e['hi']:.2f}] (n={e['n']})"


def _pct(values: list[int], q: float) -> int:
    if not values:
        return 0
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, math.ceil(q * len(ordered)) - 1)]


def render_report(
    run: dict[str, Any], summary: dict[str, Any], results: list[dict[str, Any]]
) -> str:
    pins = ", ".join(
        f"{role}: {p['provider']}/{p['model']}" for role, p in sorted(run["pins"].items())
    )
    lines = [
        f"# Eval report: {run['pipeline']} · {run['tier']}",
        "",
        f"- Run `{run['id']}` · started {run['started_at']}",
        f"- Config hash `{run['config_hash']}` · golden set `{run['golden_version']}`",
        f"- Pinned models: {pins or '—'}",
        "",
        "Values are point estimates with 95% intervals (Wilson for rates, bootstrap for means).",
        "",
        "## Overall",
        "",
        "| Metric | Value |",
        "|---|---|",
    ]
    overall = summary.get("overall", {})
    lines += [f"| {m} | {_fmt(overall.get(m))} |" for m in METRICS if m in overall]
    by_type = summary.get("by_type", {})
    if by_type:
        cols = [m for m in METRICS if any(m in v for v in by_type.values())]
        lines += [
            "",
            "## By question type",
            "",
            "| Type | " + " | ".join(cols) + " |",
            "|---" * (len(cols) + 1) + "|",
        ]
        lines += [
            f"| {t} | " + " | ".join(_fmt(by_type[t].get(m)) for m in cols) + " |"
            for t in sorted(by_type)
        ]
    latencies = [r["latency_ms"] for r in results if r.get("latency_ms") is not None]
    tokens = sum(r.get("tokens") or 0 for r in results)
    lines += [
        "",
        "## Cost and latency",
        "",
        f"- Latency: p50 {_pct(latencies, 0.5)} ms · p95 {_pct(latencies, 0.95)} ms",
        f"- Tokens: {tokens:,}",
    ]
    cal = summary.get("calibration")
    if cal:
        inter = (
            f"{cal['inter_agreement']:.2f} on {cal['inter_n']} sampled questions"
            if cal.get("inter_agreement") is not None
            else "—"
        )
        lines += [
            "",
            "## Judge calibration",
            "",
            f"- Judge vs exact numeric truth: agreement {cal['agreement']:.2f}, "
            f"Cohen's κ {cal['kappa']:.2f} (n={cal['n']})",
            f"- Primary vs secondary judge agreement: {inter}",
        ]
        if cal.get("disagreements"):
            lines.append(f"- Judge disagreements: {', '.join(cal['disagreements'])}")
    wrong = sorted(
        r["question_id"]
        for r in results
        if r.get("status") == "scored" and r.get("scores", {}).get("correct") is False
    )
    if wrong:
        lines += ["", "## Incorrect answers (first 10)", ""] + [f"- `{q}`" for q in wrong[:10]]
    if summary.get("errors"):
        lines += ["", "## Errors", ""] + [f"- `{q}`" for q in summary["errors"]]
    return "\n".join(lines) + "\n"
