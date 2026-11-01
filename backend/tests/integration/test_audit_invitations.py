"""Invitations instead of silent adds, and an audit log (roadmap M10 10.9)."""

import json
from typing import Any

import httpx
from sqlalchemy import text

from tests.helpers import client_for
from tests.integration.conftest import LOGIN, PW
from tests.integration.test_m5_api import emails, m5  # noqa: F401 - fixture

MEMBERS = "/api/v1/team/members"


def token_of(invite: dict[str, Any]) -> str:
    return str(invite["invite_url"]).rsplit("/", 1)[-1]


async def invite(ada: httpx.AsyncClient, email: str, role: str = "analyst") -> dict[str, Any]:
    r = await ada.post(MEMBERS, json={"email": email, "role": role})
    assert r.status_code == 201, r.text
    return dict(r.json())


async def test_invite_adds_no_one_until_accepted(m5: dict[str, Any]) -> None:  # noqa: F811
    ada = m5["ada"]
    inv = await invite(ada, "bob@outside.test")
    assert inv["status"] == "invited" and inv["invite_url"].startswith("/invite/")
    assert "bob@outside.test" not in await emails(ada)
    pending = (await ada.get("/api/v1/team/invitations")).json()
    assert [p["email"] for p in pending] == ["bob@outside.test"] and "token" not in json.dumps(
        pending
    )
    app = ada._transport.app
    async with client_for(app) as bob:
        peek = await bob.get(f"/api/v1/auth/invitations/{token_of(inv)}")
        assert peek.status_code == 200 and peek.json()["team"] == "northwind"
        r = await bob.post(
            "/api/v1/auth/accept-invite", json={"token": token_of(inv), "password": PW}
        )
        assert r.status_code == 200 and r.json()["team"]["slug"] == "northwind"
        assert (await bob.get("/api/v1/auth/me")).json()["role"] == "analyst"  # signed in
    assert (await emails(ada))["bob@outside.test"] == "analyst"


async def test_only_the_invited_person_can_accept(m5: dict[str, Any]) -> None:  # noqa: F811
    inv = await invite(m5["ada"], "bob@outside.test")
    async with client_for(m5["ada"]._transport.app) as other:
        r = await other.post(
            "/api/v1/auth/accept-invite", json={"token": token_of(inv), "password": "wrong-pass"}
        )
        assert r.status_code == 401
        ok = await other.post(
            "/api/v1/auth/accept-invite", json={"token": token_of(inv), "password": PW}
        )
        assert ok.status_code == 200
        again = await other.post(
            "/api/v1/auth/accept-invite", json={"token": token_of(inv), "password": PW}
        )
        assert again.status_code == 404  # one-time link


async def test_inviting_a_member_conflicts(m5: dict[str, Any]) -> None:  # noqa: F811
    r = await m5["ada"].post(MEMBERS, json={"email": "ann@northwind.test", "role": "analyst"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "already_member"


async def test_revoked_invitation_cannot_be_used(m5: dict[str, Any]) -> None:  # noqa: F811
    ada = m5["ada"]
    inv = await invite(ada, "bob@outside.test")
    pending = (await ada.get("/api/v1/team/invitations")).json()
    assert (await ada.delete(f"/api/v1/team/invitations/{pending[0]['id']}")).status_code == 204
    async with client_for(ada._transport.app) as bob:
        r = await bob.post(
            "/api/v1/auth/accept-invite", json={"token": token_of(inv), "password": PW}
        )
    assert r.status_code == 404


async def test_audit_log_for_admins_without_raw_emails(m5: dict[str, Any]) -> None:  # noqa: F811
    ada, ann = m5["ada"], m5["ann"]
    await invite(ada, "bob@outside.test")
    async with client_for(ada._transport.app) as anon:
        await anon.post(LOGIN, json={"email": "ann@northwind.test", "password": "nope-nope"})
    actions = [e["action"] for e in (await ada.get("/api/v1/team/audit")).json()]
    assert "member.invite" in actions and "login.success" in actions
    assert (await ann.get("/api/v1/team/audit")).status_code == 403
    async with m5["owner"].connect() as c:
        failure = (
            await c.execute(
                text("select detail::text from audit_events where action = 'login.failure'")
            )
        ).scalar_one()
    assert "ann@northwind.test" not in failure and "email_hash" in failure
