"""Login protection (roadmap M10 10.2): progressive lockout per email and per IP, and argon2
off the event loop so a burst of logins can't stall streaming answers."""

import asyncio
import time
from typing import Any

import httpx

from tests.conftest import DbUrls
from tests.helpers import client_for
from tests.integration.conftest import LOGIN, SeedUser, build_app


async def wrong(c: httpx.AsyncClient, email: str) -> httpx.Response:
    return await c.post(LOGIN, json={"email": email, "password": "not-the-password"})


async def test_repeated_failures_get_429_with_retry_after(
    api: httpx.AsyncClient, single: SeedUser
) -> None:
    codes = [(await wrong(api, single.email)).status_code for _ in range(5)]
    assert codes == [401] * 5
    r = await wrong(api, single.email)
    assert r.status_code == 429 and r.json()["error"]["code"] == "too_many_attempts"
    assert int(r.headers["retry-after"]) > 0
    # the right password is refused too while locked: the lock is on the account, not the guess
    ok = await api.post(LOGIN, json={"email": single.email, "password": single.password})
    assert ok.status_code == 429


async def test_success_clears_failures(api: httpx.AsyncClient, single: SeedUser) -> None:
    for _ in range(4):
        await wrong(api, single.email)
    assert (
        await api.post(LOGIN, json={"email": single.email, "password": single.password})
    ).status_code == 200
    assert [(await wrong(api, single.email)).status_code for _ in range(4)] == [401] * 4


async def test_ip_limit_spans_emails(migrated_db: DbUrls, single: SeedUser) -> None:
    app = build_app(migrated_db)
    app.state.settings = app.state.settings.model_copy(update={"login_ip_max_failures": 3})
    async with client_for(app) as c:
        for i in range(3):
            assert (await wrong(c, f"nobody{i}@example.test")).status_code == 401
        assert (await wrong(c, "someone-else@example.test")).status_code == 429


async def test_login_hash_runs_off_the_event_loop(
    api: httpx.AsyncClient, single: SeedUser, monkeypatch: Any
) -> None:
    from filing_analyst.auth import passwords

    real = passwords.verify_password

    def slow_verify(h: str, p: str) -> bool:
        time.sleep(0.3)  # a CPU-bound argon2 verification
        return real(h, p)

    monkeypatch.setattr(passwords, "verify_password", slow_verify)
    ticks = 0

    async def ticker() -> None:
        nonlocal ticks
        while True:
            await asyncio.sleep(0.05)
            ticks += 1

    t = asyncio.create_task(ticker())
    await api.post(LOGIN, json={"email": single.email, "password": single.password})
    t.cancel()
    assert ticks > 3


async def test_a_parallel_burst_cannot_outrun_the_lockout(
    api: httpx.AsyncClient, single: SeedUser
) -> None:
    """Review M10 #1: the check and the record used to be separate, so 25 guesses sent at once
    all got through. Each attempt is now counted atomically before the password is checked."""
    codes = await asyncio.gather(*[wrong(api, single.email) for _ in range(25)])
    assert sum(c.status_code == 401 for c in codes) <= 5
    assert sum(c.status_code == 429 for c in codes) >= 20


async def test_the_client_ip_comes_from_a_trusted_proxy(
    migrated_db: DbUrls, single: SeedUser
) -> None:
    """Review M10 #2: behind the Next proxy every user arrived from the web container's IP, so one
    stranger's failures locked out everyone. The forwarded client IP is used when the peer is a
    trusted proxy."""
    app = build_app(migrated_db)
    app.state.settings = app.state.settings.model_copy(
        update={"login_ip_max_failures": 3, "trusted_proxies": ["127.0.0.1/32"]}
    )
    async with client_for(app) as c:
        attacker = {"X-Forwarded-For": "203.0.113.9"}
        for i in range(3):
            await c.post(LOGIN, json={"email": f"x{i}@e.test", "password": "no"}, headers=attacker)
        assert (
            await c.post(LOGIN, json={"email": "y@e.test", "password": "no"}, headers=attacker)
        ).status_code == 429
        # someone else behind the same proxy is unaffected
        ok = await c.post(
            LOGIN,
            json={"email": single.email, "password": single.password},
            headers={"X-Forwarded-For": "198.51.100.7"},
        )
        assert ok.status_code == 200


async def test_an_attacker_cannot_lock_a_known_account_from_elsewhere(
    migrated_db: DbUrls, single: SeedUser
) -> None:
    """Review M10 #2: the per-email lock is per (email, IP), so failures from one place don't lock
    the real user out from theirs (a much higher ceiling still caps a distributed attack)."""
    app = build_app(migrated_db)
    app.state.settings = app.state.settings.model_copy(update={"trusted_proxies": ["127.0.0.1/32"]})
    async with client_for(app) as c:
        evil = {"X-Forwarded-For": "203.0.113.9"}
        for _ in range(6):
            await c.post(LOGIN, json={"email": single.email, "password": "no"}, headers=evil)
        ok = await c.post(
            LOGIN,
            json={"email": single.email, "password": single.password},
            headers={"X-Forwarded-For": "198.51.100.7"},
        )
        assert ok.status_code == 200
