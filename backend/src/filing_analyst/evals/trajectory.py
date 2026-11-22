"""Agent trajectory metrics (M12 12.5): did the agent take a sensible path to its answer?

Per question: the tools in order, whether the first one fits the question type, steps beyond
the minimum, repeated identical calls, and model switches within a role (a fallback mid-run).
Summarised per question type with tokens and latency, so a cheaper or faster answer and a
wasteful path are both visible.
"""

import json
import statistics
from typing import Any

from filing_analyst.evals.golden import Question

# the tool a well-chosen path starts with, and the fewest tool calls an answer needs
FIRST_TOOL = {
    "lookup": "get_financial_fact",
    "calculation": "get_financial_fact",
    "comparison": "get_financial_fact",
    "narrative": "search_documents",
    "team_note": "search_documents",
}
MIN_STEPS = {
    "lookup": 1,
    "calculation": 2,  # the facts, then calculate
    "comparison": 2,  # one fact per company
    "narrative": 1,
    "team_note": 1,
    "unanswerable": 0,
}


def trajectory(
    messages: list[dict[str, Any]], calls: list[tuple[str, str, str]], q: Question
) -> dict[str, Any]:
    """`calls`: (role, provider, model) of each LLM call the agent made."""
    made = [
        tc for m in messages if m.get("role") == "assistant" for tc in (m.get("tool_calls") or [])
    ]
    tools = [str(tc["name"]) for tc in made]
    keys = [(tc["name"], json.dumps(tc.get("arguments") or {}, sort_keys=True)) for tc in made]
    expected = FIRST_TOOL.get(q.type)
    models: dict[str, set[tuple[str, str]]] = {}
    for role, provider, model in calls:
        models.setdefault(role, set()).add((provider, model))
    return {
        "tools": tools,
        "steps": len(tools),
        "min_steps": MIN_STEPS.get(q.type, 0),
        "right_first_tool": None if expected is None else bool(tools) and tools[0] == expected,
        "redundant": len(keys) - len(set(keys)),
        "model_switches": sum(len(m) - 1 for m in models.values()),
    }


def _p50(xs: list[int]) -> int | None:
    return int(statistics.median(xs)) if xs else None


def summarise_trajectories(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """rows: {question_id, trajectory, tokens, latency_ms}; rows without a trajectory (other
    pipelines, errored questions) are skipped."""
    by_type: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        if r.get("trajectory"):
            by_type.setdefault(r["question_id"].rsplit("-", 1)[0], []).append(r)
    out = {}
    for qtype, rs in sorted(by_type.items()):
        ts = [r["trajectory"] for r in rs]
        firsts = [t["right_first_tool"] for t in ts if t["right_first_tool"] is not None]
        out[qtype] = {
            "n": len(rs),
            "right_first_tool": sum(firsts) / len(firsts) if firsts else None,
            "steps_over_min": statistics.mean(max(0, t["steps"] - t["min_steps"]) for t in ts),
            "redundant": statistics.mean(t["redundant"] for t in ts),
            "model_switches": sum(t["model_switches"] for t in ts),
            "tokens_p50": _p50([int(r["tokens"]) for r in rs if r.get("tokens") is not None]),
            "latency_p50_ms": _p50(
                [int(r["latency_ms"]) for r in rs if r.get("latency_ms") is not None]
            ),
        }
    return out


def render_trajectories(summary: dict[str, dict[str, Any]]) -> str:
    def pct(x: float | None) -> str:
        return "—" if x is None else f"{round(x * 100)}%"

    lines = [
        "| Type | n | Right first tool | Steps over minimum (mean) | Repeated calls (mean) "
        "| Model switches | Tokens p50 | Latency p50 |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for qtype, s in summary.items():
        latency = "—" if s["latency_p50_ms"] is None else f"{s['latency_p50_ms'] / 1000:.1f} s"
        lines.append(
            f"| {qtype} | {s['n']} | {pct(s['right_first_tool'])} | {s['steps_over_min']:.2f} "
            f"| {s['redundant']:.2f} | {s['model_switches']} | {s['tokens_p50'] or '—'} "
            f"| {latency} |"
        )
    return "\n".join(lines) + "\n"
