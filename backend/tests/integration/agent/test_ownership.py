"""One driver per run, own-note deletes, and conversation deletes that leave nothing behind
(roadmap M10 10.4, 10.5)."""

from typing import Any
from uuid import UUID

from sqlalchemy import text

from tests.integration.agent.test_api import ask, clients  # noqa: F401 - fixture

RUN_TABLES = ("agent_events", "agent_llm_responses")
CHECKPOINTS = ("checkpoints", "checkpoint_blobs", "checkpoint_writes")


async def count(owner: Any, sql: str, **params: Any) -> int:
    async with owner.connect() as c:
        return int((await c.execute(text(sql), params)).scalar_one())


async def test_resume_of_a_live_run_conflicts(clients: dict[str, Any]) -> None:  # noqa: F811
    ada = clients["ada"]
    _, events = await ask(ada, "What was Apple's revenue in fiscal 2024?")
    run_id = UUID(events[0]["run_id"])
    async with clients["owner"].begin() as c:  # as if a crash left it 'running'
        await c.execute(
            text("update agent_runs set status = 'running' where id = :r"), {"r": run_id}
        )
    runner = ada._transport.app.state.agent_runner
    runner.reserve(run_id)  # another request is driving it
    try:
        r = await ada.post(f"/api/v1/runs/{run_id}/resume", json={})
        assert r.status_code == 409 and r.json()["error"]["code"] == "run_busy"
    finally:
        runner.release(run_id)
    assert (await ada.post(f"/api/v1/runs/{run_id}/resume", json={})).status_code == 200


async def test_resume_is_rate_limited(clients: dict[str, Any]) -> None:  # noqa: F811
    ada, app = clients["ada"], clients["ada"]._transport.app
    app.state.settings = app.state.settings.model_copy(update={"rate_resume_per_user_per_min": 1})
    _, events = await ask(ada, "What was Apple's revenue in fiscal 2024?")
    run_id = events[0]["run_id"]
    codes = []
    for _ in range(2):
        async with clients["owner"].begin() as c:
            await c.execute(
                text("update agent_runs set status = 'interrupted' where id = :r"), {"r": run_id}
            )
        codes.append((await ada.post(f"/api/v1/runs/{run_id}/resume", json={})).status_code)
    assert codes == [200, 429]


async def note_by(client: Any, title: str) -> str:
    r = await client.post(
        "/api/v1/notes",
        files={"file": (f"{title}.md", f"# {title}\nAAPL services margin view.", "text/markdown")},
        data={"title": title, "company": "AAPL"},
    )
    assert r.status_code == 202, r.text
    return str(r.json()["id"])


async def test_analyst_deletes_only_own_notes(clients: dict[str, Any]) -> None:  # noqa: F811
    ada, ann = clients["ada"], clients["ann"]  # admin and analyst of the same team
    adas = await note_by(ada, "ada-view")
    anns = await note_by(ann, "ann-view")
    assert (await ann.delete(f"/api/v1/notes/{adas}")).status_code == 404
    assert (await ann.get(f"/api/v1/notes/{adas}")).status_code == 200  # still visible to the team
    assert (await ann.delete(f"/api/v1/notes/{anns}")).status_code == 204
    assert (await ada.delete(f"/api/v1/notes/{adas}")).status_code == 204


async def test_admin_deletes_any_team_note(clients: dict[str, Any]) -> None:  # noqa: F811
    anns = await note_by(clients["ann"], "ann-view")
    assert (await clients["ada"].delete(f"/api/v1/notes/{anns}")).status_code == 204


async def test_forget_conversation_leaves_nothing(clients: dict[str, Any]) -> None:  # noqa: F811
    ada, owner = clients["ada"], clients["owner"]
    r, events = await ask(ada, "What was Apple's revenue in fiscal 2024?")
    conv, run_id = r.headers["x-conversation-id"], events[0]["run_id"]
    for t in RUN_TABLES:
        assert await count(owner, f"select count(*) from {t} where run_id = :r", r=run_id) > 0  # noqa: S608
    assert await count(owner, "select count(*) from checkpoints where thread_id = :r", r=run_id) > 0
    assert (await ada.delete(f"/api/v1/conversations/{conv}")).status_code == 204
    assert await count(owner, "select count(*) from agent_runs where id = :r", r=run_id) == 0
    for t in RUN_TABLES:
        assert await count(owner, f"select count(*) from {t} where run_id = :r", r=run_id) == 0  # noqa: S608
    for t in CHECKPOINTS:
        assert await count(owner, f"select count(*) from {t} where thread_id = :r", r=run_id) == 0  # noqa: S608
    assert (
        await count(owner, "select count(*) from messages where conversation_id = :c", c=conv) == 0
    )


async def test_reservation_released_when_resume_fails_early(
    clients: dict[str, Any], monkeypatch: Any
) -> None:  # noqa: F811
    """Review M10 #3: an error between reserving and driving left the run 'busy' forever."""
    ada = clients["ada"]
    _, events = await ask(ada, "What was Apple's revenue in fiscal 2024?")
    run_id = UUID(events[0]["run_id"])
    async with clients["owner"].begin() as c:
        await c.execute(
            text("update agent_runs set status = 'interrupted' where id = :r"), {"r": run_id}
        )
    runner = ada._transport.app.state.agent_runner

    async def boom(_: UUID) -> bool:
        raise RuntimeError("db blip")

    monkeypatch.setattr(runner, "locked_elsewhere", boom)
    assert (await ada.post(f"/api/v1/runs/{run_id}/resume", json={})).status_code == 500
    runner.reserve(run_id)  # not stuck: no RunBusy
    runner.release(run_id)


async def test_a_reservation_whose_stream_never_started_goes_stale(clients: dict[str, Any]) -> None:  # noqa: F811
    runner = clients["ada"]._transport.app.state.agent_runner
    run_id = UUID(int=42)
    runner.reserve(run_id)  # e.g. the client disconnected before the stream began
    runner.reservation_ttl_s = 0.0
    runner.reserve(run_id)  # no live task behind it: the stale reservation is taken over
    runner.release(run_id)
