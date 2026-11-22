"""Deterministic markdown report for an eval run."""

import math
from decimal import Decimal
from typing import Any

from filing_analyst.evals.trajectory import render_trajectories, summarise_trajectories
from filing_analyst.llm.config import RouteConfig
from filing_analyst.llm.families import same_family_judges

METRICS = (
    "correct",
    "coverage",
    "accuracy_when_answered",
    "key_point_coverage",
    "numeric_accuracy",
    "citation_precision",
    "faithfulness",
    "abstention_precision",
    "abstention_recall",
    "leak_rate",
    "hit@5",
    "hit@10",
    "mrr",
    "evidence_recall@10",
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


def _family_warning(pins: dict[str, Any]) -> list[str]:
    same = same_family_judges({r: RouteConfig(**p) for r, p in pins.items()})
    if not same:
        return []
    return [f"- **Same-family judging:** {', '.join(same)} shares the answer model's family"]


def _human_line(h: dict[str, Any] | None) -> str:
    """Where the judge actually decides (narrative, team notes): agreement with the owner's
    labels. Never more than what was labelled."""
    n = int((h or {}).get("n") or 0)
    if n < 40:
        return f"- Judge vs human labels (narrative, team notes): pending ({n} of 40 labelled)"
    return (
        f"- Judge vs human labels (narrative, team notes): agreement {h['agreement']:.2f}, "  # type: ignore[index]
        f"Cohen's κ {h['kappa']:.2f} (n={n})"  # type: ignore[index]
    )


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
        f"- Config hash `{run['config_hash']}` · prompt `{run.get('prompt') or '—'}` · "
        f"golden set `{run['golden_version']}`",
        f"- Pinned models: {pins or '—'}",
        *_family_warning(run["pins"]),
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
    # a question served from the LLM cache says nothing about latency: measure the rest
    timed = [r for r in results if r.get("latency_ms") is not None]
    uncached = [r["latency_ms"] for r in timed if not r.get("cache_hits")]
    hits = sum(1 for r in timed if r.get("cache_hits"))
    tokens = sum(r.get("tokens") or 0 for r in results)
    costs = [Decimal(str(r["cost_usd"])) for r in results if r.get("cost_usd") is not None]
    lines += [
        "",
        "## Cost and latency",
        "",
        f"- Latency: p50 {_pct(uncached, 0.5)} ms · p95 {_pct(uncached, 0.95)} ms "
        f"(n={len(uncached)} uncached questions)",
        f"- Cache hits: {hits} of {len(timed)} questions (excluded from latency)",
        f"- Tokens: {tokens:,}",
        f"- Cost at list prices: ${sum(costs, Decimal(0)):.4f} "
        f"({len(costs)} priced questions; local models are $0)",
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
            _human_line(run.get("human_judge")),
        ]
        if cal.get("disagreements"):
            lines.append(f"- Judge disagreements: {', '.join(cal['disagreements'])}")
    trajectories = summarise_trajectories(results)
    if trajectories:
        lines += [
            "",
            "## Trajectory",
            "",
            "The path the agent took: whether its first tool fits the question type, tool calls "
            "beyond the fewest an answer needs, identical calls repeated, and model switches "
            "within a role (a fallback mid-run).",
            "",
            render_trajectories(trajectories).rstrip("\n"),
        ]
    wrong = sorted(
        r["question_id"]
        for r in results
        if r.get("status") == "scored" and r.get("scores", {}).get("correct") is False
    )
    if wrong:
        lines += ["", "## Incorrect answers (first 10)", ""] + [f"- `{q}`" for q in wrong[:10]]
    if summary.get("gold_incomplete"):
        ids = summary["gold_incomplete"]
        lines += [
            "",
            "## Retrieval coverage of the grader",
            "",
            f"{len(ids)} questions unscorable for retrieval (a company's gold evidence couldn't "
            "be located, so hit@k is not computed rather than scored on one side): "
            + ", ".join(f"`{q}`" for q in ids),
        ]
    if summary.get("errors"):
        lines += ["", "## Errors", ""] + [f"- `{q}`" for q in summary["errors"]]
    return "\n".join(lines) + "\n"
