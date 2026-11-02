"""Answer feedback (M12 12.7): one vote per user per answer, a team admin's queue, an operator
export, and nothing visible across teams."""

from typing import Any

from sqlalchemy import text

from filing_analyst.db.tenant import tenant_session
from filing_analyst.metrics import ANSWER_FEEDBACK
from tests.integration.agent.test_api import ask, clients  # noqa: F401  # fixture

Q = "What was Apple's revenue in fiscal 2024?"


async def run_of(c: Any) -> str:
    r, events = await ask(c, Q)
    assert r.status_code == 200
    return str(events[0]["run_id"])


async def test_a_vote_is_stored_and_replaced(clients: dict[str, Any]) -> None:
    ann, ada = clients["ann"], clients["ada"]  # analyst and admin of northwind
    run = await run_of(ann)
    before = ANSWER_FEEDBACK.labels("down", "wrong_number")._value.get()
    r = await ann.post(f"/api/v1/runs/{run}/feedback", json={"rating": "up"})
    assert r.status_code == 200
    r = await ann.post(
        f"/api/v1/runs/{run}/feedback",
        json={"rating": "down", "reason": "wrong_number", "note": "FY2023 figure"},
    )
    assert r.status_code == 200
    assert ANSWER_FEEDBACK.labels("down", "wrong_number")._value.get() == before + 1
    async with clients["owner"].connect() as c:
        rows = (await c.execute(text("select rating, reason, note from answer_feedback"))).all()
    assert [tuple(x) for x in rows] == [("down", "wrong_number", "FY2023 figure")]
    queue = (await ada.get("/api/v1/feedback")).json()
    assert [(i["run_id"], i["question"], i["reason"]) for i in queue] == [(run, Q, "wrong_number")]
    assert queue[0]["answer"]  # the admin sees what was rated


async def test_other_teams_and_analysts_see_nothing(clients: dict[str, Any]) -> None:
    ann, grace = clients["ann"], clients["grace"]  # northwind analyst; contoso admin
    run = await run_of(ann)
    await ann.post(f"/api/v1/runs/{run}/feedback", json={"rating": "down", "reason": "other"})
    assert (
        await grace.post(f"/api/v1/runs/{run}/feedback", json={"rating": "up"})
    ).status_code == 404
    assert (await grace.get("/api/v1/feedback")).json() == []  # contoso's queue is empty
    assert (await ann.get("/api/v1/feedback")).status_code == 403  # analysts have no queue
    other = await run_of(clients["ada"])  # a teammate's run is not mine to rate either
    assert (
        await ann.post(f"/api/v1/runs/{other}/feedback", json={"rating": "up"})
    ).status_code == 404


async def test_the_operator_export_is_per_named_team(
    clients: dict[str, Any], worker_sessionmaker: Any
) -> None:
    run = await run_of(clients["ann"])
    await clients["ann"].post(
        f"/api/v1/runs/{run}/feedback", json={"rating": "down", "reason": "incomplete"}
    )
    async with tenant_session(worker_sessionmaker, tenant_id=None, user_id=None) as s:
        north = (await s.execute(text("select * from agent.feedback_export('northwind')"))).all()
        contoso = (await s.execute(text("select * from agent.feedback_export('contoso')"))).all()
    assert [(str(r.run_id), r.question, r.reason) for r in north] == [(run, Q, "incomplete")]
    assert contoso == []
