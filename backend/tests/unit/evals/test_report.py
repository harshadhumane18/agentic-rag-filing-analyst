from filing_analyst.evals.report import render_report

RUN = {
    "id": "r1",
    "tier": "full",
    "pipeline": "naive",
    "config_hash": "abc123",
    "golden_version": "v1",
    "pins": {"reasoning": {"provider": "groq", "model": "big"}},
    "started_at": "2026-10-27T10:00:00",
}
EST = {"value": 0.8, "lo": 0.49, "hi": 0.943, "n": 10}
SUMMARY = {
    "overall": {"correct": EST, "hit@5": {"value": 0.5, "lo": 0.2, "hi": 0.8, "n": 10}},
    "by_type": {"lookup": {"correct": EST}, "narrative": {"faithfulness": EST}},
    "calibration": {
        "agreement": 0.9,
        "kappa": 0.8,
        "n": 20,
        "inter_agreement": 1.0,
        "inter_n": 4,
        "disagreements": [],
    },
    "errors": ["narrative-003"],
}
RESULTS = [
    {
        "question_id": "lookup-001",
        "status": "scored",
        "latency_ms": 100,
        "tokens": 50,
        "scores": {"correct": False},
    },
    {
        "question_id": "lookup-002",
        "status": "scored",
        "latency_ms": 300,
        "tokens": 70,
        "scores": {"correct": True},
    },
]


def test_report_contents_and_determinism() -> None:
    md = render_report(RUN, SUMMARY, RESULTS)
    assert md == render_report(RUN, SUMMARY, RESULTS)
    assert "# Eval report: naive · full" in md and "abc123" in md and "groq/big" in md
    assert "0.80 [0.49, 0.94] (n=10)" in md
    assert "| lookup |" in md and "| narrative |" in md
    assert "Cohen's κ 0.80" in md and "narrative-003" in md
    assert "p50 100 ms" in md and "p95 300 ms" in md and "lookup-001" in md


def test_cli_parser() -> None:
    from filing_analyst.scripts.evals import build_parser

    a = build_parser().parse_args(["run", "--tier", "smoke", "--run-id", "x", "--max", "5"])
    assert (a.cmd, a.tier, a.pipeline, a.run_id, a.max) == ("run", "smoke", "naive", "x", 5)
    h = build_parser().parse_args(
        ["run", "--tier", "retrieval", "--pipeline", "hybrid", "--retrieval-config", "r.yaml"]
    )
    assert (h.pipeline, str(h.retrieval_config)) == ("hybrid", "r.yaml")


def test_pin_overrides_parse() -> None:
    import pytest

    from filing_analyst.scripts.evals import build_parser, parse_pins

    a = build_parser().parse_args(
        [
            "run",
            "--tier",
            "full",
            "--pin",
            "reasoning=ollama/qwen2.5:7b-instruct",
            "--pin",
            "judge=groq/openai/gpt-oss-20b",
        ]
    )
    pins = parse_pins(a.pin)
    assert (pins["reasoning"].provider, pins["reasoning"].model) == (
        "ollama",
        "qwen2.5:7b-instruct",
    )
    assert (pins["judge"].provider, pins["judge"].model) == ("groq", "openai/gpt-oss-20b")
    with pytest.raises(SystemExit):
        parse_pins(["planner=groq/x"])


def test_report_latency_excludes_cached() -> None:
    rows = [
        {
            "question_id": "a",
            "status": "scored",
            "latency_ms": 10,
            "tokens": 5,
            "cache_hits": 3,
            "cost_usd": "0.001",
            "scores": {},
        },
        {
            "question_id": "b",
            "status": "scored",
            "latency_ms": 4000,
            "tokens": 5,
            "cache_hits": 0,
            "cost_usd": "0.002",
            "scores": {},
        },
    ]
    md = render_report(RUN, SUMMARY, rows)
    assert "p50 4000 ms" in md and "(n=1 uncached questions)" in md
    assert "Cache hits: 1 of 2 questions" in md and "$0.0030" in md


def test_report_counts_unscorable_retrieval() -> None:
    md = render_report(RUN, {**SUMMARY, "gold_incomplete": ["comparison-003", "lookup-009"]}, [])
    assert "2 questions unscorable for retrieval" in md and "`comparison-003`" in md


def test_the_report_shows_the_prompt_version() -> None:
    assert "prompt `0123456789ab`" in render_report(
        {**RUN, "prompt": "0123456789ab"}, SUMMARY, RESULTS
    )


def test_the_report_flags_a_same_family_judge() -> None:
    pins = {
        "reasoning": {"provider": "ollama", "model": "qwen2.5:7b-instruct"},
        "judge_secondary": {"provider": "ollama", "model": "qwen2.5:7b-instruct"},
    }
    assert "Same-family judging" in render_report({**RUN, "pins": pins}, SUMMARY, RESULTS)
    assert "Same-family" not in render_report(RUN, SUMMARY, RESULTS)


def test_the_report_never_claims_unlabelled_human_calibration() -> None:
    assert "pending (0 of 40 labelled)" in render_report(RUN, SUMMARY, RESULTS)
    labelled = {**RUN, "human_judge": {"n": 41, "agreement": 0.9, "kappa": 0.7}}
    assert "κ 0.70 (n=41)" in render_report(labelled, SUMMARY, RESULTS)


def test_the_report_has_a_trajectory_section_for_agent_runs() -> None:
    t = {
        "tools": ["get_financial_fact"],
        "steps": 1,
        "min_steps": 1,
        "right_first_tool": True,
        "redundant": 0,
        "model_switches": 0,
    }
    rows = [{**r, "trajectory": t} for r in RESULTS]
    assert "## Trajectory" in render_report(RUN, SUMMARY, rows)
    assert "## Trajectory" not in render_report(RUN, SUMMARY, RESULTS)
