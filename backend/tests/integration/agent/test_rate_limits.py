from typing import Any

import pytest
from sqlalchemy import text

from filing_analyst.api.rate_limit import check_rate
from filing_analyst.auth.principal import Principal, Role
from filing_analyst.db.tenant import tenant_session
from tests.integration.agent.test_api import clients  # noqa: F401 - fixture
from tests.integration.conftest import SeedUser


async def test_ask_is_limited_per_user_with_retry_after(
    clients: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:  # noqa: F811
    app = clients["ada"]._transport.app
    monkeypatch.setattr(app.state.settings, "rate_ask_per_user_per_min", 2)
    ada, ann = clients["ada"], clients["ann"]
    for _ in range(2):
        assert (
            await ada.post(
                "/api/v1/ask", json={"question": "What was Apple's revenue in fiscal 2024?"}
            )
        ).status_code == 200
    third = await ada.post(
        "/api/v1/ask", json={"question": "What was Apple's revenue in fiscal 2024?"}
    )
    assert third.status_code == 429 and third.json()["error"]["code"] == "rate_limited"
    assert 1 <= int(third.headers["retry-after"]) <= 60
    # a teammate has their own allowance
    assert (
        await ann.post("/api/v1/ask", json={"question": "What was Apple's revenue in fiscal 2024?"})
    ).status_code == 200


async def test_limits_are_per_user_and_per_team(
    app_sessionmaker: Any, single: SeedUser, contoso_admin: SeedUser, owner_engine: Any
) -> None:
    async with owner_engine.connect() as c:
        rows = (await c.execute(text("select m.user_id, m.tenant_id from memberships m"))).all()
    (ada_user, ada_team), (grace_user, grace_team) = rows[0], rows[1]
    ada = Principal(ada_user, ada_team, Role.ADMIN, "session")
    grace = Principal(grace_user, grace_team, Role.ADMIN, "session")
    waits = [
        await check_rate(app_sessionmaker, ada, "ask", per_user=5, per_team=3) for _ in range(4)
    ]
    assert (
        waits[:3] == [0, 0, 0] and waits[3] > 0
    )  # the team limit (3) bites before the user limit (5)
    assert (
        await check_rate(app_sessionmaker, grace, "ask", per_user=5, per_team=3) == 0
    )  # other team unaffected
    async with tenant_session(app_sessionmaker, tenant_id=None, user_id=None) as s:
        with pytest.raises(Exception, match="permission denied"):
            await s.execute(
                text("select * from rate_limits")
            )  # counters are only reachable via the function
