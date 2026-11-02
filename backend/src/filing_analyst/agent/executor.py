"""One run executor per API process (M11 11.1): picks up runs whose driver died (expired lease)
or that a draining process handed back, and parks orphans too old for automatic pickup."""

import asyncio
import contextlib
import logging

from filing_analyst.agent.runner import AgentRunner

log = logging.getLogger(__name__)


class RunExecutor:
    def __init__(
        self, runner: AgentRunner, poll_s: float = 2.0, park_every_s: float = 300.0
    ) -> None:
        self._runner, self._poll, self._park_every = runner, poll_s, park_every_s
        self._task: asyncio.Task[None] | None = None
        self._drives: set[asyncio.Task[bool]] = set()

    def start(self) -> None:
        self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
        await self._runner.drain()  # hands every live run back as 'queued'
        # pickups still in flight: claim_next hands a run claimed during the drain back itself
        await asyncio.gather(*self._drives, return_exceptions=True)

    async def _loop(self) -> None:
        last_park = 0.0
        loop = asyncio.get_running_loop()
        while True:
            try:
                if loop.time() - last_park >= self._park_every:
                    if n := await self._runner.sweep():
                        log.info("parked %d old orphaned runs as interrupted", n)
                    last_park = loop.time()
                # one pickup per tick, each in its own task so a long run doesn't block the loop
                drive = asyncio.create_task(self._runner.claim_next())
                self._drives.add(drive)
                drive.add_done_callback(self._drives.discard)
            except Exception:  # a DB blip: keep polling
                log.warning("run executor tick failed", exc_info=True)
            await asyncio.sleep(self._poll)
