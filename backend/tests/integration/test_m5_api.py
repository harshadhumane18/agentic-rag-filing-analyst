import json
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from filing_analyst.auth.passwords import hash_password
from filing_analyst.evals.golden import load_golden
from tests.conftest import DbUrls
from tests.factories import add_member, make_user
from tests.helpers import client_for
from tests.integration.conftest import LOGIN, PW, SeedUser, build_app


@pytest.fixture
async def m5(
    migrated_db: DbUrls, single: SeedUser, contoso_admin: SeedUser, owner_engine: AsyncEngine
) -> AsyncIterator[dict[str, Any]]:
    async with owner_engine.connect() as c:
        northwind = (
            await c.execute(text("select id from tenants where slug = 'northwind'"))
        ).scalar_one()
    ann = await make_user(owner_engine, "ann@northwind.test", hash_password(PW))
    await add_member(owner_engine, ann, northwind, "analyst")
    await make_user(owner_engine, "bob@outside.test", hash_password(PW))  # exists, no team yet
    async with owner_engine.begin() as c:  # M10: eval review needs the platform-operator flag
        await c.execute(
            text("update users set platform_operator = true where email = :e"), {"e": single.email}
        )
    app = build_app(migrated_db)
    async with client_for(app) as ada, client_for(app) as grace, client_for(app) as ann_c:
        await ada.post(LOGIN, json={"email": single.email, "password": single.password})
        await grace.post(
            LOGIN, json={"email": contoso_admin.email, "password": contoso_admin.password}
        )
        await ann_c.post(LOGIN, json={"email": "ann@northwind.test", "password": PW})
        yield {
            "ada": ada,
            "grace": grace,
            "ann": ann_c,
            "owner": owner_engine,
            "northwind": northwind,
            "ann_id": ann,
        }


async def emails(c: httpx.AsyncClient) -> dict[str, str]:
    return {m["email"]: m["role"] for m in (await c.get("/api/v1/team/members")).json()}


async def test_members_crud_with_last_admin_guard(m5: dict[str, Any]) -> None:
    ada, ann, grace = m5["ada"], m5["ann"], m5["grace"]
    assert await emails(ada) == {"ada@northwind.test": "admin", "ann@northwind.test": "analyst"}
    assert "ada@northwind.test" not in await emails(grace)  # another team
    invited = await ada.post(
        "/api/v1/team/members", json={"email": "bob@outside.test", "role": "analyst"}
    )
    assert invited.status_code == 201 and "bob@outside.test" not in await emails(ada)
    token = invited.json()["invite_url"].rsplit("/", 1)[-1]  # M10: bob joins by accepting
    async with client_for(ada._transport.app) as bob_c:
        accepted = await bob_c.post(
            "/api/v1/auth/accept-invite", json={"token": token, "password": PW}
        )
    assert accepted.status_code == 200 and (await emails(ada))["bob@outside.test"] == "analyst"
    bob = next(
        m["user_id"]
        for m in (await ada.get("/api/v1/team/members")).json()
        if m["email"] == "bob@outside.test"
    )
    assert (
        await ada.patch(f"/api/v1/team/members/{bob}", json={"role": "admin"})
    ).status_code == 200
    assert (
        await ann.patch(f"/api/v1/team/members/{bob}", json={"role": "analyst"})
    ).status_code == 403
    assert (await ann.delete(f"/api/v1/team/members/{bob}")).status_code == 403
    assert (await ada.delete(f"/api/v1/team/members/{bob}")).status_code == 204
    me = (await ada.get("/api/v1/auth/me")).json()["user_id"]
    last = await ada.patch(f"/api/v1/team/members/{me}", json={"role": "analyst"})
    assert last.status_code == 409 and last.json()["error"]["code"] == "last_admin"
    assert (await ada.delete(f"/api/v1/team/members/{me}")).status_code == 409


async def test_notifications_for_admins_and_requesters(m5: dict[str, Any]) -> None:
    ada, ann = m5["ada"], m5["ann"]
    async with m5["owner"].begin() as c:
        job = (
            await c.execute(
                text(
                    "insert into jobs (kind, payload, idempotency_key, status) values ('ingest_company', '{}', 'company:x:3', 'done') returning id"
                )
            )
        ).scalar_one()
        await c.execute(
            text(
                "insert into approvals (tenant_id, requested_by, tool, args, status) values "
                "(:t, :u, 'ingest_company', '{\"ticker\": \"F\"}', 'pending'), "
                "(:t, :u, 'ingest_company', '{\"ticker\": \"GM\"}', 'approved')"
            ),
            {"t": m5["northwind"], "u": m5["ann_id"]},
        )
        await c.execute(
            text("update approvals set decided_at = now(), job_id = :j where status = 'approved'"),
            {"j": job},
        )
    admin_kinds = sorted(n["kind"] for n in (await ada.get("/api/v1/notifications")).json())
    analyst_kinds = sorted(n["kind"] for n in (await ann.get("/api/v1/notifications")).json())
    assert admin_kinds == ["approval_requested"]
    assert analyst_kinds == ["approval_decided", "ingestion_finished"]
    assert all(n["text"] and n["at"] for n in (await ann.get("/api/v1/notifications")).json())


async def test_review_sample_labels_and_agreement(m5: dict[str, Any]) -> None:
    ada, ann = m5["ada"], m5["ann"]
    questions = load_golden("v1")
    async with m5["owner"].begin() as c:
        run = (
            await c.execute(
                text(
                    "insert into eval_runs (tier, pipeline, config_hash, config, golden_version, golden_hash, status, summary) "
                    "values ('full', 'agent', 'h', '{}', 'v1', 'g', 'done', '{\"overall\": {}}') returning id"
                )
            )
        ).scalar_one()
        for i, q in enumerate(questions):
            answer = {"answer_markdown": f"answer {q.id}", "claims": [], "abstained": False}
            await c.execute(
                text(
                    "insert into eval_results (run_id, question_id, status, output, scores) values (:r, :q, 'scored', cast(:o as jsonb), cast(:s as jsonb))"
                ),
                {
                    "r": run,
                    "q": q.id,
                    "o": json.dumps({"answer": answer}),
                    "s": json.dumps({"correct": i % 2 == 0}),
                },
            )
    assert (await ann.get("/api/v1/evals/runs")).status_code == 403  # admins only
    runs = (await ada.get("/api/v1/evals/runs")).json()
    assert runs[0]["id"] == str(run) and runs[0]["pipeline"] == "agent"
    sample = (await ada.get(f"/api/v1/evals/runs/{run}/review-sample?n=20")).json()
    assert (
        len(sample) == 20
        and sample == (await ada.get(f"/api/v1/evals/runs/{run}/review-sample?n=20")).json()
    )
    assert len({s["type"] for s in sample}) >= 5  # stratified across question types
    for item in sample[:4]:
        label = "correct" if item["system_correct"] else "wrong"
        r = await ada.post(
            f"/api/v1/evals/runs/{run}/labels",
            json={"question_id": item["question_id"], "label": label, "note": "ok"},
        )
        assert r.status_code == 200
    again = await ada.post(
        f"/api/v1/evals/runs/{run}/labels",
        json={"question_id": sample[0]["question_id"], "label": "wrong"},
    )
    assert again.status_code == 200  # relabelling updates
    relabelled = (await ada.get(f"/api/v1/evals/runs/{run}/review-sample?n=20")).json()
    assert (
        relabelled[0]["human_label"] == "wrong"
        and sum(s["human_label"] is not None for s in relabelled) == 4
    )
    agreement = (await ada.get(f"/api/v1/evals/runs/{run}/agreement")).json()
    expected = (
        3 + (0 if sample[0]["system_correct"] else 1)
    ) / 4  # sample[0] was relabelled "wrong"
    assert agreement["n"] == 4 and agreement["agreement"] == expected
    # judge calibration (M12): only the answers the judge decides, up to 40 of them
    judged = (
        await ada.get(f"/api/v1/evals/runs/{run}/review-sample?n=40&types=narrative,team_note")
    ).json()
    assert (
        judged and len(judged) <= 40 and {s["type"] for s in judged} <= {"narrative", "team_note"}
    )
    decided = agreement["judge_decided"]
    labelled = sum(s["question_id"].startswith(("narrative", "team_note")) for s in sample[:4])
    assert decided["n"] == labelled and decided["target"] == 40 and decided["status"] == "pending"


async def test_eval_review_is_for_platform_operators_only(m5: dict[str, Any]) -> None:
    """Eval runs span every team's questions: a team admin isn't automatically an operator."""
    grace = m5["grace"]  # an admin of another team, not an operator
    assert (await grace.get("/api/v1/evals/runs")).status_code == 403
    assert (await m5["ada"].get("/api/v1/evals/runs")).status_code == 200  # ada is the operator
