import pytest
from langgraph.checkpoint.memory import InMemorySaver

from filing_analyst.agent.graph import build_graph, run_config
from filing_analyst.agent.replay import RecordingChatClient, ReplayChatClient, ReplayMissError
from filing_analyst.llm.types import ChatResponse
from tests.unit.agent.test_graph import ANSWER, ScriptedLlm, call, deps, plan, reply


async def _run(llm: object, question: str = "What was Apple's revenue in fiscal 2024?") -> dict:  # type: ignore[type-arg]
    graph = build_graph(deps(llm), InMemorySaver())  # type: ignore[arg-type]
    return await graph.ainvoke({"question": question, "history": []}, run_config("r1", None, None))  # type: ignore[no-any-return]


async def test_recorded_run_replays_to_the_same_answer() -> None:
    recorded: list[tuple[str, ChatResponse]] = []

    async def sink(key: str, resp: ChatResponse) -> None:
        recorded.append((key, resp))

    live = ScriptedLlm(
        plan("Apple"),
        reply(calls=[call("get_financial_fact", ticker="AAPL")]),
        reply("done"),
        ANSWER,
    )
    original = await _run(RecordingChatClient(live, sink))
    assert len(recorded) == 4
    replayed = await _run(ReplayChatClient(recorded))
    assert replayed["answer"] == original["answer"] and not replayed["answer"]["abstained"]


async def test_a_changed_request_is_a_replay_miss() -> None:
    recorded: list[tuple[str, ChatResponse]] = []

    async def sink(key: str, resp: ChatResponse) -> None:
        recorded.append((key, resp))

    await _run(
        RecordingChatClient(
            ScriptedLlm(
                plan("Apple"),
                reply(calls=[call("get_financial_fact", ticker="AAPL")]),
                reply("done"),
                ANSWER,
            ),
            sink,
        )
    )
    with pytest.raises(ReplayMissError):
        await _run(ReplayChatClient(recorded), question="What was Apple's revenue in fiscal 2023?")
