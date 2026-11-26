"""Evaluation CLI (runs inside the worker container: fa_worker for eval storage, an fa_app
engine from FA_DB_APP_URL_EVAL for answering exactly as the API would).

  generate-templates                      write unanswerable + team-note golden questions
  generate-numeric                        write XBRL-templated lookup/calculation/comparison
  generate-narrative                      draft, filter and freeze narrative questions (Groq)
  generate-smoke                          write the smoke set's numeric (AAPL FY2024) and
                                          narrative (fixture filings, Groq) questions
  run --tier T [--pipeline naive|hybrid|agent] [--retrieval-config PATH] [--run-id ID] [--max N]
      [--pin ROLE=PROVIDER/MODEL ...]     (pins override the auto-chosen model per role)
      [--golden v2 --split dev|test] [--types T,... | --exclude-types T,...] [--allow-same-family]
                                          run or resume an eval
  report --run-id ID                      print the markdown report for a run
  benchmark [--rows 1,2,...]              M3 retrieval grid + chunking-strategy comparison
  followups [--model PROVIDER/MODEL]      M7 follow-up rewriting eval (markdown to stdout)
  nli-calibrate [--build] [--model P/M]   NLI threshold calibration (markdown to stdout)
  failures --run-id ID                    failure analysis of a run (markdown to stdout)
  golden-candidates --team SLUG [--out P] thumbs-down answers of one team, as drafts (operator)
  crosscheck [--golden v2]                numeric gold inputs vs the printed filing tables
  handcheck --run-id ID [--n 40]          a blank worksheet for the owner's hand check
  rescore --run-id ID [--reason TEXT --apply] re-grade a dev run's stored numeric answers (no LLM)
  compare --a RUN --b RUN [--metrics M,...] [--by-type]
                                          paired comparison (Δ, paired CI, p, MDE), ADR-0015
"""

import argparse
import asyncio
import datetime
import json
import os
import sys
from pathlib import Path
from typing import Any, get_args
from uuid import UUID

from sqlalchemy import text

from filing_analyst.config import get_settings
from filing_analyst.corpus.manifest import load_corpus
from filing_analyst.db.engine import make_engine, make_sessionmaker
from filing_analyst.db.tenant import tenant_session
from filing_analyst.evals.gen_templates import generate_team_note_questions, generate_unanswerable
from filing_analyst.evals.golden import (
    GOLDEN_ROOT,
    Question,
    QuestionType,
    golden_hash,
    load_golden,
    write_jsonl,
)
from filing_analyst.evals.hybrid import HybridPipeline
from filing_analyst.evals.naive import NaivePipeline, NaiveRetriever
from filing_analyst.evals.pipeline import AnswerPipeline
from filing_analyst.evals.report import render_report
from filing_analyst.evals.runner import RunDeps, resolve_pins, run_eval
from filing_analyst.ingest.embed import get_embedder
from filing_analyst.llm.client import build_llm_client
from filing_analyst.llm.config import RouteConfig, available_providers, load_llm_config
from filing_analyst.llm.types import DataClass
from filing_analyst.retrieval.rerank import CrossEncoderReranker, IdentityReranker, Reranker
from filing_analyst.retrieval.retriever import Retriever
from filing_analyst.retrieval.rewrite import load_synonyms
from filing_analyst.retrieval.types import RetrievalConfig, load_retrieval_config

CONFIG = Path("config")
VERSION = "v1"
SMOKE_IDS = Path("evals") / "smoke" / VERSION / "questions.txt"
# The smoke mini-corpus filings (tests/fixtures/sec/filings/index.json).
SMOKE_ACCESSIONS = frozenset(
    {
        "0000320193-24-000123",  # AAPL 10-K FY2024
        "0000320193-25-000008",  # AAPL 10-Q Q1 FY2025
        "0000104169-24-000056",  # WMT 10-K FY2024
        "0000019617-24-000611",  # JPM 10-Q Q3 2024
    }
)


def generate_templates() -> int:
    corpus = load_corpus(CONFIG / "corpus.yaml")
    out = GOLDEN_ROOT / VERSION
    unanswerable, notes = generate_unanswerable(corpus), generate_team_note_questions()
    write_jsonl(out / "unanswerable.jsonl", unanswerable)
    write_jsonl(out / "team_note.jsonl", notes)
    print(f"wrote {len(unanswerable)} unanswerable and {len(notes)} team-note questions to {out}")
    return 0


async def generate_numeric_cmd() -> int:
    from filing_analyst.corpus.manifest import load_concepts
    from filing_analyst.evals.gen_numeric import generate_numeric
    from filing_analyst.xbrl.facts import FinancialFacts

    s = get_settings()
    if s.db_worker_url is None:
        sys.exit("FA_DB_WORKER_URL is required")
    engine = make_engine(s.db_worker_url.get_secret_value())
    try:
        facts = FinancialFacts(make_sessionmaker(engine), load_concepts(CONFIG / "concepts.yaml"))
        questions = await generate_numeric(facts, load_corpus(CONFIG / "corpus.yaml"))
    finally:
        await engine.dispose()
    out = GOLDEN_ROOT / VERSION
    for kind in ("lookup", "calculation", "comparison"):
        write_jsonl(out / f"{kind}.jsonl", [q for q in questions if q.type == kind])
    counts = {
        k: sum(q.type == k for q in questions) for k in ("lookup", "calculation", "comparison")
    }
    print(f"wrote numeric questions to {out}: {counts}")
    return 0


LATEST_SQL = """
select c.ticker, greatest(
    (select max(f.fiscal_year) from filings f where f.cik = c.cik and f.form = '10-K'),
    (select max(x.fiscal_year) from xbrl_facts x where x.cik = c.cik and x.fiscal_period = 'FY')
) as fy from companies c
"""


async def generate_v2_cmd() -> int:
    """Golden v2: regenerated numeric sets, v1's hand-designed sets carried over, future
    questions past each company's latest data; every question gets its frozen split."""
    from filing_analyst.corpus.manifest import load_concepts
    from filing_analyst.evals.gen_v2 import carry_over, future_questions, generate_numeric_v2
    from filing_analyst.xbrl.facts import FinancialFacts

    s = get_settings()
    if s.db_worker_url is None:
        sys.exit("FA_DB_WORKER_URL is required")
    corpus = load_corpus(CONFIG / "corpus.yaml")
    engine = make_engine(s.db_worker_url.get_secret_value())
    try:
        sm = make_sessionmaker(engine)
        facts = FinancialFacts(sm, load_concepts(CONFIG / "concepts.yaml"))
        numeric = await generate_numeric_v2(facts, corpus)
        async with tenant_session(sm, tenant_id=None, user_id=None) as ses:
            latest = {r.ticker: int(r.fy) for r in await ses.execute(text(LATEST_SQL)) if r.fy}
    finally:
        await engine.dispose()
    carried = carry_over(load_golden("v1"))  # its fixed "fiscal 2026" questions are dropped
    this_year = datetime.date.today().year
    questions = numeric + carried + future_questions(corpus, latest, this_year)
    out = GOLDEN_ROOT / "v2"
    kinds = ("lookup", "calculation", "comparison", "narrative", "team_note", "unanswerable")
    for kind in kinds:
        write_jsonl(out / f"{kind}.jsonl", [q for q in questions if q.type == kind])
    counts = {k: sum(q.type == k for q in questions) for k in kinds}
    test = {k: sum(q.type == k and q.split == "test" for q in questions) for k in kinds}
    print(f"wrote golden v2 to {out}: {counts}; test split {test}")
    return 0


async def generate_smoke_cmd() -> int:
    from filing_analyst.corpus.manifest import load_concepts
    from filing_analyst.evals.gen_numeric import generate_smoke_numeric
    from filing_analyst.xbrl.facts import FinancialFacts

    s = get_settings()
    if s.db_worker_url is None:
        sys.exit("FA_DB_WORKER_URL is required")
    engine = make_engine(s.db_worker_url.get_secret_value())
    aapl = next(c for c in load_corpus(CONFIG / "corpus.yaml").companies if c.ticker == "AAPL")
    try:
        facts = FinancialFacts(make_sessionmaker(engine), load_concepts(CONFIG / "concepts.yaml"))
        questions = await generate_smoke_numeric(facts, aapl)
    finally:
        await engine.dispose()
    write_jsonl(GOLDEN_ROOT / VERSION / "smoke_numeric.jsonl", questions)
    print(f"wrote {len(questions)} smoke numeric questions: {[q.id for q in questions]}")
    return await _generate_smoke_narrative()


async def _generate_smoke_narrative() -> int:
    from filing_analyst.evals.gen_narrative import build_smoke_narrative, sample_sections

    s = get_settings()
    app_url = os.environ.get("FA_DB_APP_URL_EVAL", "")
    if s.db_worker_url is None or not app_url:
        sys.exit("FA_DB_WORKER_URL and FA_DB_APP_URL_EVAL are required")
    worker_engine, app_engine = (
        make_engine(s.db_worker_url.get_secret_value()),
        make_engine(app_url),
    )
    llm = build_llm_client(s, make_sessionmaker(app_engine))
    try:
        samples = await sample_sections(
            make_sessionmaker(worker_engine),
            load_corpus(CONFIG / "corpus.yaml"),
            only_accessions=SMOKE_ACCESSIONS,
            change_pairs=False,
        )
        questions = await build_smoke_narrative(llm, samples)
    finally:
        await llm.aclose()
        await worker_engine.dispose()
        await app_engine.dispose()
    write_jsonl(GOLDEN_ROOT / VERSION / "smoke_narrative.jsonl", questions)
    print(f"wrote {len(questions)} smoke narrative questions: {[q.id for q in questions]}")
    return 0


async def generate_narrative_cmd() -> int:
    from filing_analyst.evals.gen_narrative import build_narrative, sample_sections

    s = get_settings()
    app_url = os.environ.get("FA_DB_APP_URL_EVAL", "")
    if s.db_worker_url is None or not app_url:
        sys.exit("FA_DB_WORKER_URL and FA_DB_APP_URL_EVAL are required")
    worker_engine, app_engine = (
        make_engine(s.db_worker_url.get_secret_value()),
        make_engine(app_url),
    )
    llm = build_llm_client(s, make_sessionmaker(app_engine))
    try:
        samples = await sample_sections(
            make_sessionmaker(worker_engine), load_corpus(CONFIG / "corpus.yaml")
        )
        questions = await build_narrative(llm, samples)
    finally:
        await llm.aclose()
        await worker_engine.dispose()
        await app_engine.dispose()
    write_jsonl(GOLDEN_ROOT / VERSION / "narrative.jsonl", questions)
    print(f"wrote {len(questions)} narrative questions (from {len(samples)} sampled sections)")
    return 0


def parse_pins(items: list[str] | None) -> dict[str, RouteConfig]:
    """`ROLE=PROVIDER/MODEL` (the model id may itself contain '/')."""
    from filing_analyst.evals.runner import ROLES

    pins: dict[str, RouteConfig] = {}
    for item in items or []:
        role, _, route = item.partition("=")
        provider, _, model = route.partition("/")
        if role not in ROLES or not provider or not model:
            sys.exit(f"bad --pin {item!r}: expected ROLE=PROVIDER/MODEL with ROLE in {ROLES}")
        pins[role] = RouteConfig(provider=provider, model=model)
    return pins


def data_class_for(q: Question) -> DataClass:
    return DataClass.PRIVATE if q.type == "team_note" else DataClass.PUBLIC


QUESTION_TYPES = frozenset(get_args(QuestionType))


def parse_types(raw: str | None) -> frozenset[str] | None:
    """`--types` / `--exclude-types`: comma-separated question types."""
    if raw is None:
        return None
    types = frozenset(t.strip() for t in raw.split(",") if t.strip())
    if not types or not types <= QUESTION_TYPES:
        sys.exit(f"bad question types {raw!r}: expected some of {sorted(QUESTION_TYPES)}")
    return types


def selection_suffix(types: frozenset[str] | None, exclude: frozenset[str] | None) -> str:
    """The type filter as part of the run's golden hash, like the split: a run never resumes
    with a different question set."""
    if types:
        return ":types=" + ",".join(sorted(types))
    if exclude:
        return ":exclude=" + ",".join(sorted(exclude))
    return ""


def select_questions(
    tier: str,
    golden: str = VERSION,
    split: str | None = None,
    *,
    types: frozenset[str] | None = None,
    exclude_types: frozenset[str] | None = None,
) -> list[Question]:
    if types and exclude_types:
        raise ValueError("pass --types or --exclude-types, not both")
    questions = load_golden(golden, split=split)
    if tier == "smoke":
        ids = {line.strip() for line in SMOKE_IDS.read_text().splitlines() if line.strip()}
        questions = [q for q in questions if q.id in ids]
    if types:
        questions = [q for q in questions if q.type in types]
    if exclude_types:
        questions = [q for q in questions if q.type not in exclude_types]
    return questions


async def run(
    tier: str,
    pipeline_name: str,
    run_id: str | None,
    max_q: int | None,
    retrieval_config: Path | None = None,
    pin_overrides: dict[str, RouteConfig] | None = None,
    golden: str = VERSION,
    split: str | None = None,
    allow_same_family: bool = False,
    types: frozenset[str] | None = None,
    exclude_types: frozenset[str] | None = None,
) -> int:
    if split is not None and golden == "v1":
        sys.exit("v1 has no dev/test split; use --golden v2")
    s = get_settings()
    app_url = os.environ.get("FA_DB_APP_URL_EVAL", "")
    if s.db_worker_url is None or not app_url:
        sys.exit(
            "FA_DB_WORKER_URL and FA_DB_APP_URL_EVAL are required (run in the worker container)"
        )
    worker_engine, app_engine = (
        make_engine(s.db_worker_url.get_secret_value()),
        make_engine(app_url),
    )
    sm_worker, sm_app = make_sessionmaker(worker_engine), make_sessionmaker(app_engine)
    llm = build_llm_client(s, sm_app)
    try:
        cfg = load_llm_config(s.llm_config_path)
        pins = resolve_pins(cfg, available_providers(cfg, os.environ)) | (pin_overrides or {})
        from filing_analyst.llm.families import same_family_judges

        if (same := same_family_judges(pins)) and not allow_same_family:
            sys.exit(
                f"{', '.join(same)} is from the answer model's family ({pins['reasoning'].model}): "
                "pin a judge from another family, or pass --allow-same-family (the report says so)"
            )
        pipeline: AnswerPipeline
        if pipeline_name == "naive":
            pipeline = NaivePipeline(
                NaiveRetriever(sm_app, get_embedder(s)), llm, data_class_for, prices=cfg.prices
            )
        elif pipeline_name == "hybrid":
            # defaults chosen by the M3 benchmark (ADR-0008)
            rcfg = load_retrieval_config(retrieval_config or CONFIG / "retrieval.yaml")
            reranker: Reranker = (
                CrossEncoderReranker(
                    rcfg.rerank_model,
                    s.data_dir / "models",
                    s.embedding_threads,
                    device=s.embedding_device,
                )
                if rcfg.rerank
                else IdentityReranker()
            )
            retriever = Retriever(
                sm_app,
                get_embedder(s),
                reranker,
                load_corpus(CONFIG / "corpus.yaml").companies,
                load_synonyms(CONFIG / "synonyms.yaml"),
                rcfg,
                llm,
            )
            pipeline = HybridPipeline(retriever, llm, data_class_for, prices=cfg.prices)
        elif pipeline_name == "agent":
            from filing_analyst.agent.factory import build_agent_deps
            from filing_analyst.evals.agent_pipeline import AgentPipeline

            pipeline = AgentPipeline(build_agent_deps(s, sm_app, llm, sec=None), cfg.prices)
        else:
            sys.exit(f"unknown pipeline {pipeline_name}")
        deps = RunDeps(
            sm_worker=sm_worker,
            sm_app=sm_app,
            judge_client=llm,
            pins=pins,
            golden_version=golden,
            # the split is part of what was measured: a dev run never resumes as a test run
            golden_hash=golden_hash(golden)
            + (f":{split}" if split else "")
            + selection_suffix(types, exclude_types),
            models={"embedding": s.embedding_model, "nli": s.nli_repo},
        )
        rid = await run_eval(
            tier,
            pipeline,
            questions=select_questions(
                tier, golden, split, types=types, exclude_types=exclude_types
            ),
            deps=deps,
            run_id=UUID(run_id) if run_id else None,
            max_questions=max_q,
        )
        async with tenant_session(sm_worker, tenant_id=None, user_id=None) as ses:
            status = (
                await ses.execute(text("select status from eval_runs where id = :r"), {"r": rid})
            ).scalar()
    finally:
        await llm.aclose()
        await worker_engine.dispose()
        await app_engine.dispose()
    print(
        f"run {rid}: {status}"
        + ("" if status == "done" else " (paused: re-run with --run-id to resume)")
    )
    return 0


async def benchmark(rows: list[str] | None) -> int:
    """Retrieval tier over the M3 grid (k=10), then the best row x 3 chunking strategies on the
    questions whose filings have all three (big tech). Prints a markdown report."""
    from filing_analyst.evals.benchmark import ROWS, BenchRow, TimedPipeline, render_benchmark

    s = get_settings()
    app_url = os.environ.get("FA_DB_APP_URL_EVAL", "")
    if s.db_worker_url is None or not app_url:
        sys.exit("FA_DB_WORKER_URL and FA_DB_APP_URL_EVAL are required")
    worker_engine, app_engine = (
        make_engine(s.db_worker_url.get_secret_value()),
        make_engine(app_url),
    )
    sm_worker, sm_app = make_sessionmaker(worker_engine), make_sessionmaker(app_engine)
    llm = build_llm_client(s, sm_app)
    corpus = load_corpus(CONFIG / "corpus.yaml")
    embedder, synonyms = get_embedder(s), load_synonyms(CONFIG / "synonyms.yaml")
    rerankers: dict[str, Reranker] = {}
    deps = RunDeps(sm_worker, sm_app, llm, {}, VERSION, golden_hash(VERSION))
    questions = load_golden(VERSION)

    async def run_row(label: str, cfg: RetrievalConfig, qs: list[Question]) -> BenchRow:
        if cfg.rerank and cfg.rerank_model not in rerankers:
            rerankers[cfg.rerank_model] = CrossEncoderReranker(
                cfg.rerank_model,
                s.data_dir / "models",
                s.embedding_threads,
                device=s.embedding_device,
            )
        reranker = rerankers[cfg.rerank_model] if cfg.rerank else IdentityReranker()
        retriever = Retriever(sm_app, embedder, reranker, corpus.companies, synonyms, cfg, llm)
        timed = TimedPipeline(HybridPipeline(retriever, llm, data_class_for, k=10))
        rid = await run_eval("retrieval", timed, questions=qs, deps=deps, judge=False)
        async with tenant_session(sm_worker, tenant_id=None, user_id=None) as ses:
            summary = (
                await ses.execute(text("select summary from eval_runs where id = :r"), {"r": rid})
            ).scalar()
        print(f"  {label}: run {rid}", file=sys.stderr)
        return BenchRow(label, str(rid), summary or {}, timed.percentile(50), timed.percentile(95))

    def hit10(r: BenchRow) -> float:
        return float(r.summary.get("overall", {}).get("hit@10", {}).get("value", 0.0))

    try:
        grid = [
            await run_row(label, RetrievalConfig.model_validate(cfg), questions)
            for label, cfg in ROWS
            if rows is None or label.split()[0] in rows
        ]
        best_label, best_cfg = next(
            (label, cfg) for label, cfg in ROWS if label == max(grid, key=hit10).label
        )
        big_tech = {c.ticker for c in corpus.companies if c.sector == "big_tech"}
        subset = [q for q in questions if q.tickers and set(q.tickers) <= big_tech]
        strategies = [
            await run_row(
                f"{best_label.split(' ', 1)[1]} · {strategy}",
                RetrievalConfig.model_validate(best_cfg | {"strategy": strategy}),
                subset,
            )
            for strategy in ("fixed", "section", "section_tables")
        ]
    finally:
        await llm.aclose()
        await worker_engine.dispose()
        await app_engine.dispose()
    print(f"# Retrieval benchmark ({VERSION}, golden `{golden_hash(VERSION)[:12]}`)\n")
    print(
        "Retrieval tier, k=10, CPU (query embedding, DB, reranking). Values are point estimates "
        "with 95% intervals; n counts questions with gold evidence. Latency is per search.\n"
    )
    print(render_benchmark(grid, "Stage grid (all questions, section_tables)"))
    print(render_benchmark(strategies, f"Chunking strategies (big-tech subset, n={len(subset)})"))
    return 0


async def report(run_id: str) -> int:
    s = get_settings()
    if s.db_worker_url is None:
        sys.exit("FA_DB_WORKER_URL is required")
    engine = make_engine(s.db_worker_url.get_secret_value())
    try:
        async with tenant_session(make_sessionmaker(engine), tenant_id=None, user_id=None) as ses:
            row = (
                await ses.execute(text("select * from eval_runs where id = :r"), {"r": run_id})
            ).one()
            results = (
                (
                    await ses.execute(
                        text(
                            "select question_id, status, latency_ms, tokens, scores, "
                            "(output->>'cache_hits')::int as cache_hits, "
                            "output->>'cost_usd' as cost_usd, output->'trajectory' as trajectory "
                            "from eval_results "
                            "where run_id = :r order by question_id"
                        ),
                        {"r": run_id},
                    )
                )
                .mappings()
                .all()
            )
            labels = (
                await ses.execute(
                    text(
                        "select h.question_id, h.label = 'correct' as human, "
                        "coalesce((e.scores->>'correct')::boolean, false) as system "
                        "from human_labels h join eval_results e on e.run_id = h.run_id "
                        "and e.question_id = h.question_id where h.run_id = :r"
                    ),
                    {"r": run_id},
                )
            ).all()
    finally:
        await engine.dispose()
    from filing_analyst.evals.review_router import JUDGE_DECIDED, _agreement

    decided = [r for r in labels if r.question_id.startswith(JUDGE_DECIDED)]
    j_agree, j_kappa = _agreement([r.human for r in decided], [r.system for r in decided])
    run_info: dict[str, Any] = {
        "human_judge": {"n": len(decided), "agreement": j_agree, "kappa": j_kappa},
        "id": str(row.id),
        "tier": row.tier,
        "pipeline": row.pipeline,
        "config_hash": row.config_hash,
        "prompt": (row.config or {}).get("prompt"),
        "golden_version": row.golden_version,
        "pins": row.pins,
        "started_at": row.started_at.isoformat(),
    }
    print(render_report(run_info, row.summary or {}, [dict(r) for r in results]), end="")
    return 0


async def rescore_cmd(run_id: str, reason: str, apply: bool) -> int:
    """Re-grade a finished dev run's stored numeric answers with the current grader (no LLM).
    Old and new grades and the old headline numbers stay in the run's summary."""
    from filing_analyst.evals.rescore import check_rescorable, rescored
    from filing_analyst.evals.runner import run_summary

    s = get_settings()
    if s.db_worker_url is None:
        sys.exit("FA_DB_WORKER_URL is required")
    engine = make_engine(s.db_worker_url.get_secret_value())
    try:
        async with tenant_session(make_sessionmaker(engine), tenant_id=None, user_id=None) as ses:
            run = (
                await ses.execute(
                    text(
                        "select tier, status, summary, golden_version, golden_hash, "
                        "config->>'prompt' as prompt from eval_runs where id = :r for update"
                    ),
                    {"r": run_id},
                )
            ).one()
            check_rescorable(run.golden_hash, run.status, run.summary)
            names = {
                str(r.ticker): str(r.name)
                for r in (await ses.execute(text("select ticker, name from companies"))).all()
            }
            questions = {q.id: q for q in load_golden(run.golden_version, split="dev")}
            rows_sql = text(
                "select question_id, status, scores, judge, output from eval_results "
                "where run_id = :r order by question_id"
            )
            rows = (await ses.execute(rows_sql, {"r": run_id})).all()
            changes: dict[str, list[bool | None]] = {}
            for row in rows:
                if row.status != "scored":
                    continue
                q = questions[row.question_id]
                new = rescored(q, row.scores, (row.output or {}).get("answer"), names)
                if new is None:
                    continue
                changes[q.id] = [row.scores.get("numeric_correct"), new["numeric_correct"]]
                print(f"{q.id}: {changes[q.id][0]} -> {changes[q.id][1]} | {new['graded_value']}")
                if apply:
                    await ses.execute(
                        text(
                            "update eval_results set scores = cast(:s as jsonb) "
                            "where run_id = :r and question_id = :q"
                        ),
                        {"s": json.dumps(new), "r": run_id, "q": q.id},
                    )
            print(f"run {run_id}: {len(changes)} of {len(rows)} grades change (apply={apply})")
            if apply:
                rows = (await ses.execute(rows_sql, {"r": run_id})).all()
                asked = [questions[r.question_id] for r in rows]
                summary = run_summary(rows, run.tier, asked, run.prompt)
                if summary is None:
                    raise ValueError("the run has unavailable questions")
                entry = {
                    "reason": reason,
                    "at": datetime.datetime.now(datetime.UTC).isoformat(),
                    "grades": changes,
                    "overall_before": run.summary.get("overall"),
                }
                summary["rescored"] = [*run.summary.get("rescored", []), entry]
                await ses.execute(
                    text("update eval_runs set summary = cast(:s as jsonb) where id = :r"),
                    {"s": json.dumps(summary), "r": run_id},
                )
    finally:
        await engine.dispose()
    return 0


async def failures_cmd(run_id: str) -> int:
    from filing_analyst.evals.failures import analyse_run, render

    s = get_settings()
    if s.db_worker_url is None:
        sys.exit("FA_DB_WORKER_URL is required")
    engine = make_engine(s.db_worker_url.get_secret_value())
    try:
        async with tenant_session(make_sessionmaker(engine), tenant_id=None, user_id=None) as ses:
            run_row = (
                await ses.execute(
                    text(
                        "select pipeline, tier, pins, golden_version from eval_runs where id = :r"
                    ),
                    {"r": run_id},
                )
            ).one()
            rows = (
                (
                    await ses.execute(
                        text(
                            "select question_id, scores, output from eval_results "
                            "where run_id = :r order by question_id"
                        ),
                        {"r": run_id},
                    )
                )
                .mappings()
                .all()
            )
    finally:
        await engine.dispose()
    pins = run_row.pins or {}
    models = ", ".join(f"{k}: {v['provider']}/{v['model']}" for k, v in sorted(pins.items()))
    run_info = {"id": run_id, "pipeline": run_row.pipeline, "tier": run_row.tier}
    failures = analyse_run(run_row.golden_version, [dict(r) for r in rows])
    sys.stdout.write(render(failures, len(rows), {**run_info, "models": models or "auto"}))
    return 0


async def followups_cmd(model: str | None) -> int:
    from filing_analyst.evals.followups import render, run_followups

    s = get_settings()
    # in the worker container the API's URL is blanked; evals use the eval app URL (as `run`)
    app_url = os.environ.get("FA_DB_APP_URL_EVAL") or s.db_app_url.get_secret_value()
    engine = make_engine(app_url)
    llm = build_llm_client(s, make_sessionmaker(engine))
    pin = None
    if model:
        provider, _, name = model.partition("/")
        pin = RouteConfig(provider=provider, model=name)
    try:
        results = await run_followups(llm, pin)
    finally:
        await llm.aclose()
        await engine.dispose()
    sys.stdout.write(render(results, model or "auto (fast role)"))
    return 0


async def nli_calibrate_cmd(build: bool, model: str | None) -> int:
    from filing_analyst.agent.nli import OnnxNli
    from filing_analyst.evals import nli_calibration as cal

    s = get_settings()
    if s.db_worker_url is None:
        sys.exit("FA_DB_WORKER_URL is required (run in the worker container)")
    engine = make_engine(s.db_worker_url.get_secret_value())
    sm = make_sessionmaker(engine)
    try:
        if build:
            # the LLM cache belongs to the app role (as in `run`); the worker role can't write it
            app_url = os.environ.get("FA_DB_APP_URL_EVAL", "")
            llm = build_llm_client(s, make_sessionmaker(make_engine(app_url)) if app_url else sm)
            provider, _, name = (model or "").partition("/")
            pin = RouteConfig(provider=provider, model=name) if model else None
            try:
                cal.write_set(await cal.build_set(sm, llm, pin))
            finally:
                await llm.aclose()
        pairs = cal.load_set()
        nli = OnnxNli(s.nli_repo, cache_dir=s.data_dir / "models" / "nli")
        threshold, table = cal.report(pairs, await cal.score_set(sm, nli, pairs))
    finally:
        await engine.dispose()
    sys.stdout.write(
        "# NLI threshold calibration\n\n"
        f"Model `{s.nli_repo}`. Set `evals/nli/v1.jsonl` ({len(pairs)} pairs; labels by "
        "construction, not human-annotated). Generated by `make eval-nli`.\n\n"
        f"**Chosen threshold: {threshold:.3f}** (lowest with precision ≥ {cal.MIN_PRECISION} on "
        "the dev split; test split held out).\n\n" + table
    )
    return 0


COMPARE_METRICS = ("correct", "numeric_correct", "faithful", "abstain_correct", "hit_at_10")
RUNS_SQL = "select id, pipeline, tier, golden_version from eval_runs where id in (:a, :b)"


async def compare_cmd(a: str, b: str, metrics: list[str], by_type: bool) -> int:
    from filing_analyst.evals.stats import compare_rows, render_comparison

    s = get_settings()
    if s.db_worker_url is None:
        sys.exit("FA_DB_WORKER_URL is required")
    engine = make_engine(s.db_worker_url.get_secret_value())
    try:
        async with tenant_session(make_sessionmaker(engine), tenant_id=None, user_id=None) as ses:
            runs = {
                str(r.id): r
                for r in await ses.execute(
                    text(RUNS_SQL),
                    {"a": a, "b": b},
                )
            }
            rows: dict[str, dict[str, dict[str, Any]]] = {a: {}, b: {}}
            for run_id in (a, b):
                for r in await ses.execute(
                    text(
                        "select question_id, scores from eval_results "
                        "where run_id = :r and status = 'scored'"
                    ),
                    {"r": run_id},
                ):
                    rows[run_id][r.question_id] = r.scores or {}
    finally:
        await engine.dispose()
    if set(runs) != {a, b}:
        sys.exit("both runs must exist")
    if runs[a].golden_version != runs[b].golden_version:
        sys.exit("the runs use different golden sets: a paired comparison needs the same one")
    label_a, label_b = runs[a].pipeline, runs[b].pipeline
    if label_a == label_b:
        label_a, label_b = f"{label_a} {a[:8]}", f"{label_b} {b[:8]}"
    groups: dict[str, set[str] | None] = {"all": None}
    if by_type:
        for qid in rows[a].keys() | rows[b].keys():
            groups.setdefault(qid.rsplit("-", 1)[0], set()).add(qid)  # type: ignore[union-attr]
    for name, ids in groups.items():
        ra, rb = (
            (rows[a], rows[b])
            if ids is None
            else tuple({k: v for k, v in rows[x].items() if k in ids} for x in (a, b))
        )
        table = [c for m in metrics if (c := compare_rows(ra, rb, m))]
        if table:
            print(f"\n### {name}\n")
            print(render_comparison(table, label_a, label_b), end="")
    return 0


async def crosscheck_cmd(golden: str, strategy: str) -> int:
    from filing_analyst.evals.crosscheck import crosscheck, render_crosscheck

    s = get_settings()
    if s.db_worker_url is None:
        sys.exit("FA_DB_WORKER_URL is required")
    engine = make_engine(s.db_worker_url.get_secret_value())
    try:
        questions = [q for q in load_golden(golden) if q.expected.kind == "numeric"]
        results = await crosscheck(make_sessionmaker(engine), questions, strategy)
    finally:
        await engine.dispose()
    print(render_crosscheck(results, golden), end="")
    return 0


HANDCHECK_SQL = """
select e.question_id, e.scores, f.source_url from eval_results e
left join lateral (
    select fl.source_url from xbrl_facts x join filings fl on fl.accession = x.accession
    where x.cik = :cik and x.concept = :concept and x.fiscal_year = :fy
      and x.fiscal_period = :fp limit 1
) f on true
where e.run_id = :r and e.question_id = :q and e.status = 'scored'
"""


async def handcheck_cmd(run_id: str, n: int) -> int:
    """A worksheet for the owner's hand check (M12 12.2): never filled in by code."""
    from filing_analyst.evals.golden import FactLocator
    from filing_analyst.evals.review_router import stratified

    s = get_settings()
    if s.db_worker_url is None:
        sys.exit("FA_DB_WORKER_URL is required")
    engine = make_engine(s.db_worker_url.get_secret_value())
    rows = []
    try:
        async with tenant_session(make_sessionmaker(engine), tenant_id=None, user_id=None) as ses:
            golden = await ses.scalar(
                text("select golden_version from eval_runs where id = :r"), {"r": run_id}
            )
            if golden is None:
                sys.exit("no such run")
            numeric = [q for q in load_golden(golden) if q.expected.kind == "numeric"]
            for q in stratified(numeric, len(numeric)):
                loc = next(e for e in q.evidence if isinstance(e, FactLocator))
                r = (
                    await ses.execute(
                        text(HANDCHECK_SQL),
                        {
                            "r": run_id,
                            "q": q.id,
                            "cik": loc.cik,
                            "concept": loc.concept,
                            "fy": loc.fiscal_year,
                            "fp": loc.fiscal_period,
                        },
                    )
                ).first()
                if r is not None:
                    rows.append((q, r))
                if len(rows) == n:
                    break
    finally:
        await engine.dispose()
    from filing_analyst.evals.handcheck import render_handcheck

    print(render_handcheck(run_id, [(q, r.scores or {}, r.source_url) for q, r in rows]), end="")
    return 0


async def golden_candidates_cmd(team: str, out: Path | None) -> int:
    """Thumbs-down answers of one named team, as drafts for a person to turn into golden
    questions. They are the team's private data: written outside the repo by default, never
    into evals/golden/, and only when an operator runs this for that team."""
    import json

    s = get_settings()
    if s.db_worker_url is None:
        sys.exit("FA_DB_WORKER_URL is required")
    path = out or s.data_dir / "golden-candidates" / f"{team}.jsonl"
    if GOLDEN_ROOT.resolve() in path.resolve().parents:
        sys.exit("candidates are drafts: write them outside evals/golden/")
    engine = make_engine(s.db_worker_url.get_secret_value())
    try:
        async with tenant_session(make_sessionmaker(engine), tenant_id=None, user_id=None) as ses:
            rows = (
                await ses.execute(text("select * from agent.feedback_export(:t)"), {"t": team})
            ).all()
    finally:
        await engine.dispose()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for r in rows:
            draft = {
                "source": "feedback",
                "team": team,
                "run_id": str(r.run_id),
                "question": r.question,
                "answer_markdown": (r.answer or {}).get("answer_markdown"),
                "reason": r.reason,
                "note": r.note,
                "rated_at": r.created_at.isoformat(),
            }
            f.write(json.dumps(draft) + "\n")
    print(f"wrote {len(rows)} candidate(s) for {team} to {path}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="filing_analyst.scripts.evals")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("generate-templates")
    sub.add_parser("generate-numeric")
    sub.add_parser("generate-narrative")
    sub.add_parser("generate-smoke")
    sub.add_parser("generate-v2")
    fa = sub.add_parser("failures")
    fa.add_argument("--run-id", required=True)
    fu = sub.add_parser("followups")
    fu.add_argument("--model", help="PROVIDER/MODEL (default: the fast role's first route)")
    nc = sub.add_parser("nli-calibrate")
    nc.add_argument("--build", action="store_true", help="(re)build the labelled set first")
    nc.add_argument("--model", help="PROVIDER/MODEL for restatements (default: fast role)")
    r = sub.add_parser("run")
    r.add_argument("--tier", choices=["retrieval", "smoke", "full"], required=True)
    r.add_argument("--pipeline", choices=["naive", "hybrid", "agent"], default="naive")
    r.add_argument("--retrieval-config", type=Path, help="retrieval YAML (hybrid only)")
    r.add_argument("--pin", action="append", help="ROLE=PROVIDER/MODEL (repeatable)")
    r.add_argument("--run-id")
    r.add_argument("--max", type=int)
    r.add_argument("--golden", default=VERSION, help="golden set version (v1, v2)")
    r.add_argument("--split", choices=["dev", "test"], help="v2+: tune on dev, report on test")
    r.add_argument("--allow-same-family", action="store_true", help="judge = answerer's family")
    sel = r.add_mutually_exclusive_group()
    sel.add_argument("--types", help="only these question types, comma-separated")
    sel.add_argument("--exclude-types", help="all but these question types, comma-separated")
    bench = sub.add_parser("benchmark")
    bench.add_argument("--rows", help="comma-separated row ids, e.g. 1,2,3,4a (default: all)")
    rep = sub.add_parser("report")
    rep.add_argument("--run-id", required=True)
    gc = sub.add_parser("golden-candidates")
    gc.add_argument("--team", required=True, help="team slug")
    gc.add_argument("--out", type=Path, help="JSONL path (default: <data dir>/golden-candidates)")
    cc = sub.add_parser("crosscheck")
    cc.add_argument("--golden", default="v2")
    cc.add_argument("--strategy", default="section_tables")
    hc = sub.add_parser("handcheck")
    hc.add_argument("--run-id", required=True)
    hc.add_argument("--n", type=int, default=40)
    rs = sub.add_parser("rescore")
    rs.add_argument("--run-id", required=True)
    rs.add_argument("--reason", default="")
    rs.add_argument("--apply", action="store_true", help="write the new grades")
    cmp_ = sub.add_parser("compare")
    cmp_.add_argument("--a", required=True, help="baseline run id")
    cmp_.add_argument("--b", required=True, help="candidate run id")
    cmp_.add_argument("--metrics", default=",".join(COMPARE_METRICS))
    cmp_.add_argument("--by-type", action="store_true")
    return parser


def main() -> None:
    args = build_parser().parse_args()
    if args.cmd == "generate-templates":
        sys.exit(generate_templates())
    if args.cmd == "generate-numeric":
        sys.exit(asyncio.run(generate_numeric_cmd()))
    if args.cmd == "generate-narrative":
        sys.exit(asyncio.run(generate_narrative_cmd()))
    if args.cmd == "generate-smoke":
        sys.exit(asyncio.run(generate_smoke_cmd()))
    if args.cmd == "generate-v2":
        sys.exit(asyncio.run(generate_v2_cmd()))
    if args.cmd == "run":
        sys.exit(
            asyncio.run(
                run(
                    args.tier,
                    args.pipeline,
                    args.run_id,
                    args.max,
                    args.retrieval_config,
                    parse_pins(args.pin),
                    args.golden,
                    args.split,
                    args.allow_same_family,
                    parse_types(args.types),
                    parse_types(args.exclude_types),
                )
            )
        )
    if args.cmd == "failures":
        sys.exit(asyncio.run(failures_cmd(args.run_id)))
    if args.cmd == "rescore":
        sys.exit(asyncio.run(rescore_cmd(args.run_id, args.reason, args.apply)))
    if args.cmd == "followups":
        sys.exit(asyncio.run(followups_cmd(args.model)))
    if args.cmd == "nli-calibrate":
        sys.exit(asyncio.run(nli_calibrate_cmd(args.build, args.model)))
    if args.cmd == "golden-candidates":
        sys.exit(asyncio.run(golden_candidates_cmd(args.team, args.out)))
    if args.cmd == "crosscheck":
        sys.exit(asyncio.run(crosscheck_cmd(args.golden, args.strategy)))
    if args.cmd == "handcheck":
        sys.exit(asyncio.run(handcheck_cmd(args.run_id, args.n)))
    if args.cmd == "compare":
        sys.exit(asyncio.run(compare_cmd(args.a, args.b, args.metrics.split(","), args.by_type)))
    if args.cmd == "benchmark":
        sys.exit(asyncio.run(benchmark(args.rows.split(",") if args.rows else None)))
    sys.exit(asyncio.run(report(args.run_id)))


if __name__ == "__main__":
    main()
