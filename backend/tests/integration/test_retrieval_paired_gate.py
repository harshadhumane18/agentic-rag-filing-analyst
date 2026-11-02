"""Nightly paired retrieval gate (M12 12.6): the retrieval tier on the mini corpus, question by
question against main's recorded rows. No LLM, $0. Fails only on a significant loss (paired
95% CI below 0, ADR-0015). `--record` rewrites the rows (do it on main)."""

import json
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import text

from filing_analyst.corpus.manifest import load_corpus
from filing_analyst.db.tenant import tenant_session
from filing_analyst.evals.gate import paired_gate
from filing_analyst.evals.golden import golden_hash, load_golden
from filing_analyst.evals.hybrid import HybridPipeline
from filing_analyst.evals.runner import RunDeps, run_eval
from filing_analyst.ingest.embed import FastEmbedder
from filing_analyst.retrieval.rerank import IdentityReranker
from filing_analyst.retrieval.retriever import Retriever
from filing_analyst.retrieval.rewrite import load_synonyms
from filing_analyst.retrieval.types import load_retrieval_config
from filing_analyst.scripts.evals import data_class_for
from tests.integration.test_smoke_gate import BACKEND, SMOKE, build_mini_corpus

pytestmark = pytest.mark.nightly
ROWS = SMOKE / "retrieval_rows.json"


async def test_retrieval_is_not_worse_than_main(
    request: pytest.FixtureRequest,
    deps: Any,
    migrated_db: Any,
    worker_sessionmaker: Any,
    app_sessionmaker: Any,
    tmp_path: Path,
) -> None:
    embedder = FastEmbedder("BAAI/bge-small-en-v1.5", 384, Path.home() / ".cache" / "fastembed")
    await build_mini_corpus(deps, embedder, worker_sessionmaker, migrated_db.owner, tmp_path)
    ids = SMOKE.joinpath("questions.txt").read_text().split()
    questions = [q for q in load_golden("v1") if q.id in ids]
    retriever = Retriever(
        app_sessionmaker,
        embedder,
        IdentityReranker(),
        load_corpus(BACKEND / "config" / "corpus.yaml").companies,
        load_synonyms(BACKEND / "config" / "synonyms.yaml"),
        load_retrieval_config(BACKEND / "config" / "retrieval.yaml"),
    )
    pipeline = HybridPipeline(retriever, None, data_class_for)  # type: ignore[arg-type]  # no LLM
    run_deps = RunDeps(worker_sessionmaker, app_sessionmaker, None, {}, "v1", golden_hash("v1"))  # type: ignore[arg-type]
    run_id = await run_eval("retrieval", pipeline, questions=questions, deps=run_deps)
    async with tenant_session(worker_sessionmaker, tenant_id=None, user_id=None) as s:
        current = {
            r.question_id: r.scores
            for r in await s.execute(
                text(
                    "select question_id, scores from eval_results "
                    "where run_id = :r and status = 'scored'"
                ),
                {"r": run_id},
            )
        }
    if request.config.getoption("--record"):
        ROWS.write_text(json.dumps(current, indent=1, sort_keys=True) + "\n")
        return
    baseline = json.loads(ROWS.read_text())
    assert paired_gate(baseline, current, "hit_at_10") == []
    assert paired_gate(baseline, current, "mrr") == []
