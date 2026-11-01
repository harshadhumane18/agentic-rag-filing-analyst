import json
from uuid import uuid4

from pydantic import TypeAdapter

from filing_analyst.agent.events import AgentEvent, PlanEvent, ToolCallEvent, to_sse
from filing_analyst.agent.state import Budgets, Usage, exceeded


def test_sse_format_and_round_trip() -> None:
    rid = uuid4()
    ev = PlanEvent(run_id=rid, seq=3, steps=["Look up revenue", "Compute growth"])
    sse = to_sse(ev)
    assert sse.startswith("event: plan\nid: 3\ndata: ") and sse.endswith("\n\n")
    data = json.loads(sse.split("data: ", 1)[1])
    back = TypeAdapter(AgentEvent).validate_python(data)
    assert back == ev
    call = TypeAdapter(AgentEvent).validate_python(
        {
            "type": "tool_call",
            "run_id": str(rid),
            "seq": 4,
            "name": "calculate",
            "args": {"expr": "1+1"},
        }
    )
    assert isinstance(call, ToolCallEvent) and call.args == {"expr": "1+1"}


def test_budgets_each_trip() -> None:
    b = Budgets(max_steps=8, max_tokens=10_000, max_seconds=90)
    assert exceeded(b, Usage(steps=7, tokens=9_999, started_at=0.0), now=89.0) is None
    assert exceeded(b, Usage(steps=8, tokens=0, started_at=0.0), now=1.0) == "steps"
    assert exceeded(b, Usage(steps=0, tokens=10_000, started_at=0.0), now=1.0) == "tokens"
    assert exceeded(b, Usage(steps=0, tokens=0, started_at=0.0), now=90.0) == "time"
