"""SEC EDGAR HTTP client: contact User-Agent, polite rate limit, retries, disk cache."""

import asyncio
import hashlib
import json
import re
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import httpx

from filing_analyst.llm.resilience import backoff_delay

MAX_RATE_PER_S = 10.0  # SEC fair-access ceiling
MAX_RETRIES = 4


class SecError(Exception):
    pass


class SecNotFoundError(SecError):
    pass


class EdgarClient:
    def __init__(
        self,
        user_agent: str,
        rate_per_s: float,
        cache_dir: Path,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if not re.search(r"\S+@\S+\.\S+", user_agent):
            raise ValueError("SEC requires a User-Agent with a contact email")
        if not 0 < rate_per_s <= MAX_RATE_PER_S:
            raise ValueError(f"rate must be in (0, {MAX_RATE_PER_S}] requests/second")
        self._interval = 1.0 / rate_per_s
        self._cache = cache_dir / "sec"
        self._sleep, self._clock = sleep, clock
        self._next_slot = 0.0
        self._lock = asyncio.Lock()
        self._http = httpx.AsyncClient(
            headers={"User-Agent": user_agent, "Accept-Encoding": "gzip, deflate"},
            timeout=60.0,
            transport=transport,
            follow_redirects=True,
        )

    async def aclose(self) -> None:
        await self._http.aclose()

    async def get_json(self, url: str, *, ttl_s: float | None = None) -> Any:
        return json.loads(await self.get_bytes(url, ttl_s=ttl_s))

    async def get_bytes(self, url: str, *, ttl_s: float | None = None) -> bytes:
        path = self._cache / hashlib.sha256(url.encode()).hexdigest()
        if path.exists() and (ttl_s is None or time.time() - path.stat().st_mtime < ttl_s):
            return path.read_bytes()
        body = await self._fetch(url)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(body)
        tmp.replace(path)  # atomic: a crash never leaves a half-written cache entry
        return body

    async def _throttle(self) -> None:
        async with self._lock:
            now = self._clock()
            wait = self._next_slot - now
            if wait > 0:
                await self._sleep(wait)
            self._next_slot = max(now, self._next_slot) + self._interval

    async def _fetch(self, url: str) -> bytes:
        for attempt in range(MAX_RETRIES + 1):
            await self._throttle()
            try:
                resp = await self._http.get(url)
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                if attempt == MAX_RETRIES:
                    raise SecError(f"{url}: {type(exc).__name__}") from exc
                await self._sleep(backoff_delay(attempt, base=1.0, cap=30.0))
                continue
            if resp.status_code == 200:
                return resp.content
            if resp.status_code == 404:
                raise SecNotFoundError(url)
            if resp.status_code == 429 or resp.status_code >= 500:
                if attempt == MAX_RETRIES:
                    raise SecError(f"{url}: HTTP {resp.status_code} after {MAX_RETRIES} retries")
                await self._sleep(backoff_delay(attempt, base=1.0, cap=30.0))
                continue
            raise SecError(f"{url}: HTTP {resp.status_code}")
        raise AssertionError("unreachable")
