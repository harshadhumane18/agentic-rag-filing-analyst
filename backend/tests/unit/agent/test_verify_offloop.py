"""The verify node must not block the event loop: NLI is CPU-bound (roadmap M9 9.4)."""

import asyncio
import time
from typing import Any

from langchain_core.runnables import RunnableConfig

from filing_analyst.agent.nli import NliScores
from filing_analyst.agent.nodes import make_nodes
from filing_analyst.agent.state import evidence_to_dict
from filing_analyst.answers.schema import Answer, Claim
from tests.unit.agent.test_graph import ScriptedLlm, deps
from tests.unit.agent.test_verify import chunk


class SlowNli:
    def scores(self, pairs: list[tuple[str, str]]) -> list[NliScores]:
        time.sleep(0.3)  # a CPU-bound model run
        return [NliScores(0.9, 0.0) for _ in pairs]


async def test_verify_does_not_block_event_loop() -> None:
    from dataclasses import replace

    d = replace(deps(ScriptedLlm()), nli=SlowNli())
    verify = make_nodes(d)["verify"]
    src = chunk("Services net sales grew on App Store revenue.")
    claim = Claim(text="Services grew.", kind="textual", citations=[src.ref])
    draft = Answer(answer_markdown="", claims=[claim], confidence=0.5, abstained=False)
    state: dict[str, Any] = {
        "evidence": [evidence_to_dict(src)],
        "draft": draft.model_dump(mode="json"),
    }
    ticks = 0

    async def ticker() -> None:
        nonlocal ticks
        while True:
            await asyncio.sleep(0.05)
            ticks += 1

    t = asyncio.create_task(ticker())
    await verify(state, RunnableConfig(configurable={}))
    t.cancel()
    assert ticks > 3
