"""CI smoke gate: the smoke tier end to end on a mini-corpus, LLM responses replayed from
tests/fixtures/evals (record with `make eval-record-smoke`), compared with the baseline.

Two parts, as in the freeze evals: team-note questions are private, so they may only go to a
private-safe provider (Groq); the rest run on the main pins. Each part has its own baseline."""

import json
import os
from pathlib import Path
from typing import Any
from uuid import UUID

import httpx
import pytest
import respx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from filing_analyst.corpus.manifest import load_corpus
from filing_analyst.db.tenant import tenant_session
from filing_analyst.evals.gate import gate_failures
from filing_analyst.evals.golden import golden_hash, load_golden
from filing_analyst.evals.hybrid import HybridPipeline
from filing_analyst.evals.runner import RunDeps, resolve_pins, run_eval
from filing_analyst.ingest.embed import FastEmbedder
from filing_analyst.ingest.pipeline import Deps, ingest_filing, load_xbrl
from filing_analyst.jobs.worker import JobContext
from filing_analyst.llm.client import build_llm_client
from filing_analyst.llm.config import RouteConfig, available_providers, load_llm_config
from filing_analyst.llm.protocols import ChatClient
from filing_analyst.notes.pipeline import NoteDeps, ingest_note
from filing_analyst.retrieval.rerank import IdentityReranker
from filing_analyst.retrieval.retriever import Retriever
from filing_analyst.retrieval.rewrite import load_synonyms
from filing_analyst.retrieval.types import load_retrieval_config
from filing_analyst.scripts.evals import data_class_for, parse_pins
from filing_analyst.scripts.seed import seed
from filing_analyst.sec.submissions import companyfacts_url
from tests.conftest import DbUrls
from tests.fixtures_util import filing_index, load_json
from tests.helpers import test_settings
from tests.integration.test_ingest_pipeline import ctx, filing_payload, mock_document
from tests.smoke_llm import FixtureChatClient, RecordingChatClient, StaleSmokeFixturesError

pytestmark = pytest.mark.model

SM = async_sessionmaker[AsyncSession]
BACKEND = Path(__file__).resolve().parents[2]
FIXTURES = BACKEND / "tests" / "fixtures" / "evals"
SMOKE = BACKEND / "evals" / "smoke" / "v1"
PINS = FIXTURES / "pins.json"
BASELINES = {"main": SMOKE / "baseline.json", "team_note": SMOKE / "baseline_team_note.json"}
PIN_ENV = {"main": "SMOKE_PINS", "team_note": "SMOKE_TEAM_PINS"}


async def build_mini_corpus(
    deps: Deps, embedder: FastEmbedder, worker_sm: SM, owner_url: str, data_dir: Path
) -> None:
    """The four fixture filings (section_tables, real embedder), AAPL XBRL, seeded demo notes."""
    deps = Deps(
        worker_sm, deps.edgar, embedder, deps.corpus, deps.concepts, strategies=("section_tables",)
    )
    with respx.mock:
        for row in filing_index():
            mock_document(row)
            await ingest_filing(deps, ctx("ingest_filing", filing_payload(row)))
        respx.get(companyfacts_url("0000320193")).mock(
            return_value=httpx.Response(200, json=load_json("companyfacts_aapl.json"))
        )
        await load_xbrl(deps, ctx("load_xbrl", {"cik": "0000320193"}))
    await seed(owner_url, "pw-123456", data_dir)
    async with tenant_session(worker_sm, tenant_id=None, user_id=None) as s:
        jobs = (
            await s.execute(
                text("select id, payload, tenant_id from jobs where kind = 'ingest_note'")
            )
        ).all()
    for j in jobs:
        job = JobContext(UUID(str(j.id)), "ingest_note", j.payload, j.tenant_id, None, 1, _noop)
        await ingest_note(NoteDeps(worker_sm, embedder, data_dir), job)


async def _noop(_: dict[str, object]) -> None:
    return None


async def test_smoke_gate(
    request: pytest.FixtureRequest,
    deps: Deps,
    migrated_db: DbUrls,
    worker_sessionmaker: SM,
    app_sessionmaker: SM,
    tmp_path: Path,
) -> None:
    record = bool(request.config.getoption("--record"))
    client: ChatClient
    llm = None
    if record:
        settings = test_settings()
        cfg = load_llm_config(settings.llm_config_path)
        # SMOKE_PINS / SMOKE_TEAM_PINS="reasoning=PROVIDER/MODEL,judge=..." record with chosen models
        pins = {
            part: parse_pins(os.environ[env].split(","))
            if os.environ.get(env)
            else resolve_pins(cfg, available_providers(cfg, os.environ))
            for part, env in PIN_ENV.items()
        }
        llm = build_llm_client(settings, app_sessionmaker)
        client = RecordingChatClient(llm, FIXTURES)
    elif not PINS.exists():
        pytest.skip("no smoke fixtures recorded yet; run `make eval-record-smoke` with API keys")
    else:
        pins = {
            part: {r: RouteConfig(**p) for r, p in by_role.items()}
            for part, by_role in json.loads(PINS.read_text()).items()
        }
        client = FixtureChatClient(FIXTURES)

    embedder = FastEmbedder("BAAI/bge-small-en-v1.5", 384, Path.home() / ".cache" / "fastembed")
    await build_mini_corpus(deps, embedder, worker_sessionmaker, migrated_db.owner, tmp_path)
    ids = SMOKE.joinpath("questions.txt").read_text().split()
    questions = [q for q in load_golden("v1") if q.id in ids]
    assert len(questions) == len(ids), "smoke ids missing from the golden set"
    # the gate tracks the default pipeline (M3, ADR-0008): vector search + metadata filters
    corpus = load_corpus(BACKEND / "config" / "corpus.yaml")
    retriever = Retriever(
        app_sessionmaker,
        embedder,
        IdentityReranker(),
        corpus.companies,
        load_synonyms(BACKEND / "config" / "synonyms.yaml"),
        load_retrieval_config(BACKEND / "config" / "retrieval.yaml"),
    )
    parts = {
        "main": [q for q in questions if q.type != "team_note"],
        "team_note": [q for q in questions if q.type == "team_note"],
    }
    summaries: dict[str, dict[str, Any]] = {}
    try:
        for part, asked in parts.items():
            pipeline = HybridPipeline(retriever, client, data_class_for)
            run_deps = RunDeps(
                worker_sessionmaker, app_sessionmaker, client, pins[part], "v1", golden_hash("v1")
            )
            run_id = await run_eval("smoke", pipeline, questions=asked, deps=run_deps)
            summaries[part] = await finished_summary(worker_sessionmaker, run_id)
    finally:
        if llm is not None:
            await llm.aclose()

    if record:
        dumped = {
            part: {r: p.model_dump() for r, p in by_role.items()} for part, by_role in pins.items()
        }
        PINS.write_text(json.dumps(dumped, indent=1) + "\n")
        for part, path in BASELINES.items():
            path.write_text(json.dumps(summaries[part], indent=1, sort_keys=True) + "\n")
        return
    floors = json.loads((SMOKE / "floors.json").read_text())
    for part, path in BASELINES.items():
        limits = floors if part == "main" else None  # any leak fails in both parts
        assert gate_failures(json.loads(path.read_text()), summaries[part], limits) == [], part


async def finished_summary(sm: SM, run_id: UUID) -> dict[str, Any]:
    async with tenant_session(sm, tenant_id=None, user_id=None) as s:
        row = (
            await s.execute(
                text("select status, summary from eval_runs where id = :r"), {"r": run_id}
            )
        ).one()
        if row.status == "done":
            return dict(row.summary)
        why = (
            await s.execute(
                text(
                    "select question_id, output from eval_results "
                    "where run_id = :r and status = 'provider_unavailable'"
                ),
                {"r": run_id},
            )
        ).all()
    pytest.fail(f"run paused (provider unavailable), re-record later: {why}")


async def test_fixture_client_miss_is_stale(tmp_path: Path) -> None:
    from filing_analyst.llm.types import ChatRequest, Message

    req = ChatRequest(messages=[Message(role="user", content="x")])
    with pytest.raises(StaleSmokeFixturesError, match="make eval-record-smoke"):
        await FixtureChatClient(tmp_path).chat(req, role="reasoning")
