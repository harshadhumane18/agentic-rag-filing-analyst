from dataclasses import replace
from decimal import Decimal
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from filing_analyst.agent.deps import AgentDeps
from filing_analyst.agent.state import Evidence
from filing_analyst.agent.tools.registry import ToolContext
from filing_analyst.auth.principal import Principal, Role
from filing_analyst.db.tenant import tenant_session
from tests.embedders import HashEmbedder
from tests.factories import TenantWorld

SM = async_sessionmaker[AsyncSession]


def ctx(
    deps: AgentDeps, principal: Principal | None = None, evidence: list[Evidence] = ()
) -> ToolContext:  # type: ignore[assignment]
    return ToolContext(principal, {e.id: e for e in evidence}, deps)


async def test_get_financial_fact_and_calculate(agent_deps: AgentDeps) -> None:
    reg = agent_deps.registry
    rev24 = await reg.call(
        "get_financial_fact",
        {"ticker": "aapl", "metric": "revenue", "fiscal_year": 2024},
        ctx(agent_deps),
    )
    rev23 = await reg.call(
        "get_financial_fact",
        {"ticker": "AAPL", "metric": "revenue", "fiscal_year": 2023},
        ctx(agent_deps),
    )
    (f24,), (f23,) = rev24.evidence, rev23.evidence
    assert f24.ref.value == Decimal("391035000000") and "391035000000" in f24.text  # type: ignore[union-attr]
    ev = [replace(f24, id="E1"), replace(f23, id="E2")]
    growth = await reg.call(
        "calculate",
        {
            "expr": "(a - b) / b * 100",
            "inputs": {"a": {"evidence_id": "E1"}, "b": {"evidence_id": "E2"}},
        },
        ctx(agent_deps, evidence=ev),
    )
    assert growth.ok and abs(growth.evidence[0].ref.result - Decimal("2.0220")) < Decimal("0.0001")  # type: ignore[union-attr]
    missing = await reg.call(
        "get_financial_fact",
        {"ticker": "AAPL", "metric": "revenue", "fiscal_year": 2001},
        ctx(agent_deps),
    )
    assert missing.ok and not missing.evidence


async def test_calculate_refuses_team_note_inputs_and_unverifiable_values(
    agent_deps: AgentDeps,
) -> None:
    from filing_analyst.answers.schema import ChunkRef

    ref = ChunkRef(
        chunk_id=UUID(int=1),
        document_id=UUID(int=2),
        char_start=0,
        char_end=10,
        source_kind="team_note",
    )
    note = Evidence("E1", ref, "Our model assumes 74% margin", "team_note")
    table = Evidence(
        "E2",
        ref.model_copy(update={"source_kind": "filing"}),
        "Total net sales | 391,035",
        "filing",
    )
    reg = agent_deps.registry
    refused = await reg.call(
        "calculate",
        {"expr": "a * 2", "inputs": {"a": {"evidence_id": "E1", "value": "74"}}},
        ctx(agent_deps, evidence=[note]),
    )
    assert not refused.ok and "team note" in (refused.error or "")
    made_up = await reg.call(
        "calculate",
        {"expr": "a * 2", "inputs": {"a": {"evidence_id": "E2", "value": "500,000"}}},
        ctx(agent_deps, evidence=[table]),
    )
    assert not made_up.ok
    ok = await reg.call(
        "calculate",
        {"expr": "a / 1000", "inputs": {"a": {"evidence_id": "E2", "value": "391,035"}}},
        ctx(agent_deps, evidence=[table]),
    )
    assert ok.ok and ok.evidence[0].ref.result == Decimal("391.035")  # type: ignore[union-attr]


async def test_search_documents_respects_team_scope(
    agent_deps: AgentDeps, worker_sessionmaker: SM, two_tenants: tuple[TenantWorld, TenantWorld]
) -> None:
    a, b = two_tenants
    body = "Zephyrine checks suggest Apple services upside."
    async with tenant_session(worker_sessionmaker, tenant_id=a.tenant_id, user_id=None) as s:
        doc = (
            await s.execute(
                text(
                    "insert into documents (tenant_id, source_kind, title, text, content_hash, parser_version) "
                    "values (:t, 'team_note', 'n', :x, '\\x01', '3') returning id"
                ),
                {"t": a.tenant_id, "x": body},
            )
        ).scalar_one()
        await s.execute(
            text(
                "insert into chunks (document_id, tenant_id, strategy, ordinal, kind, text, embed_text, char_start, "
                "char_end, source_kind, company_cik, embedding) values (:d, :t, 'section_tables', 0, 'text', :x, :x, 0, 10, "
                "'team_note', '0000320193', cast(:v as vector))"
            ),
            {
                "d": doc,
                "t": a.tenant_id,
                "x": body,
                "v": "["
                + ",".join(f"{x:.6f}" for x in HashEmbedder().embed_documents([body])[0])
                + "]",
            },
        )
    args = {"query": "Zephyrine services upside", "tickers": ["AAPL"]}

    def who(w: TenantWorld) -> Principal:
        return Principal(w.admin_id, w.tenant_id, Role.ANALYST, "session")

    seen_a = await agent_deps.registry.call("search_documents", args, ctx(agent_deps, who(a)))
    seen_b = await agent_deps.registry.call("search_documents", args, ctx(agent_deps, who(b)))
    assert any(e.source_kind == "team_note" for e in seen_a.evidence)
    assert not any(e.source_kind == "team_note" for e in seen_b.evidence) and seen_b.evidence


async def test_compare_sections_finds_changes(
    agent_deps: AgentDeps, worker_sessionmaker: SM
) -> None:
    old = "Intro paragraph about competition in smartphones and services.\n\nSupply chain risks remain in Asia for components."
    new = old + "\n\nNew risk: artificial intelligence regulation could limit product features."
    async with tenant_session(worker_sessionmaker, tenant_id=None, user_id=None) as s:
        for year, body in ((2021, old), (2022, new)):
            doc = (
                await s.execute(
                    text(
                        "insert into documents (tenant_id, source_kind, title, text, content_hash, parser_version, "
                        "company_cik, fiscal_year, form) values (null, 'filing', 't', :x, :h, '3', '0000320193', :y, "
                        "'10-K') returning id"
                    ),
                    {"x": body, "h": bytes([year % 256]), "y": year},
                )
            ).scalar_one()
            await s.execute(
                text(
                    "insert into sections (document_id, ordinal, key, title, char_start, char_end) values (:d, 0, '1A', 'Risk', 0, :n)"
                ),
                {"d": doc, "n": len(body)},
            )
            await s.execute(
                text(
                    "insert into chunks (document_id, tenant_id, strategy, ordinal, kind, text, embed_text, char_start, "
                    "char_end, source_kind, company_cik, embedding) values (:d, null, 'section_tables', 0, 'text', :x, :x, "
                    "0, :n, 'filing', '0000320193', cast(:v as vector))"
                ),
                {"d": doc, "x": body, "n": len(body), "v": "[" + ",".join(["0.05"] * 384) + "]"},
            )
    res = await agent_deps.registry.call(
        "compare_sections",
        {"ticker": "AAPL", "section_key": "1A", "year_a": 2021, "year_b": 2022},
        ctx(agent_deps),
    )
    assert res.ok and len(res.evidence) == 1 and res.evidence[0].text.startswith("[added] New risk")


async def test_coverage_statuses(agent_deps: AgentDeps) -> None:
    cov = agent_deps.coverage
    assert (await cov.resolve("Apple")).status == "in_corpus"
    assert (await cov.resolve("aapl")).ticker == "AAPL"
    ford = await cov.resolve("F")
    assert (ford.status, ford.cik) == ("registrant_not_ingested", "0000037996")
    assert (await cov.resolve("Acme Rocket Widgets")).status == "unknown"


async def test_calculate_refuses_figures_typed_into_the_expression(agent_deps: AgentDeps) -> None:
    # Literal figures would bypass provenance: every real number must come in as evidence.
    reg = agent_deps.registry
    typed = await reg.call(
        "calculate",
        {"expr": "(75022 - 131895) / 574785000000 * 100", "inputs": {}},
        ctx(agent_deps),
    )
    assert not typed.ok and "inputs" in (typed.error or "")
    rev = (
        await reg.call(
            "get_financial_fact",
            {"ticker": "AAPL", "metric": "revenue", "fiscal_year": 2024},
            ctx(agent_deps),
        )
    ).evidence[0]
    ok = await reg.call(
        "calculate",
        {"expr": "a / 1000000 * 100 / 2", "inputs": {"a": {"evidence_id": "E1"}}},
        ctx(agent_deps, evidence=[replace(rev, id="E1")]),
    )
    assert ok.ok  # small constants and powers of ten are fine


async def test_calculate_accepts_evidence_ids_as_variables(agent_deps: AgentDeps) -> None:
    reg = agent_deps.registry
    rev = (
        await reg.call(
            "get_financial_fact",
            {"ticker": "AAPL", "metric": "revenue", "fiscal_year": 2024},
            ctx(agent_deps),
        )
    ).evidence[0]
    op = (
        await reg.call(
            "get_financial_fact",
            {"ticker": "AAPL", "metric": "operating_income", "fiscal_year": 2024},
            ctx(agent_deps),
        )
    ).evidence[0]
    ev = [replace(op, id="E1"), replace(rev, id="E2")]
    for expr in ("E1 / E2 * 100", "E1.value / E2.value * 100"):
        res = await reg.call(
            "calculate", {"expr": expr, "inputs": {}}, ctx(agent_deps, evidence=ev)
        )
        assert res.ok, res.error
        assert abs(res.evidence[0].ref.result - Decimal("31.51")) < Decimal("0.01")  # type: ignore[union-attr]
        assert res.evidence[0].ref.inputs == {"E1": "E1", "E2": "E2"}  # type: ignore[union-attr]


async def test_coverage_matches_company_names_as_people_write_them(
    agent_deps: AgentDeps, worker_sessionmaker: SM
) -> None:
    from filing_analyst.agent.coverage import Coverage

    async with tenant_session(worker_sessionmaker, tenant_id=None, user_id=None) as s:
        for cik, ticker, name in (
            ("0000789019", "MSFT", "MICROSOFT CORP"),
            ("0000019617", "JPM", "JPMORGAN CHASE & CO"),
            ("0001018724", "AMZN", "AMAZON COM INC"),
        ):
            await s.execute(
                text(
                    "insert into companies (cik, ticker, name, sector, fiscal_year_end) values (:c, :t, :n, 'big_tech', '1231') on conflict do nothing"
                ),
                {"c": cik, "t": ticker, "n": name},
            )
    cov = agent_deps.coverage
    for written, ticker in (
        ("Microsoft Corp.", "MSFT"),
        ("MICROSOFT CORP", "MSFT"),
        ("JPMorgan Chase & Co.", "JPM"),
        ("Amazon.com", "AMZN"),
        ("AMAZON COM INC", "AMZN"),
        ("Apple Inc.", "AAPL"),
        ("the Apple", "AAPL"),
    ):
        got = await cov.resolve(written)
        assert (got.status, got.ticker) == ("in_corpus", ticker), written
    offline = Coverage(agent_deps.sm_app, None)  # no SEC lookup available (e.g. evals)
    assert (await offline.resolve("Some Unlisted Name")).status == "unverified"
