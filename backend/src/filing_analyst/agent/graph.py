"""The agent graph (spec 8.1, ADR-0009: LangGraph for orchestration only)."""

from typing import Any

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from filing_analyst.agent.approvals import make_approval_nodes
from filing_analyst.agent.deps import AgentDeps
from filing_analyst.agent.nodes import Emit, make_nodes
from filing_analyst.agent.state import AgentState
from filing_analyst.auth.principal import Principal
from filing_analyst.telemetry import get_tracer

RECURSION_LIMIT = 80  # far above any budget-bounded run; a hard stop, never the normal exit


def run_config(
    run_id: str, emit: Emit | None, principal: Principal | None, eval_mode: bool = False
) -> RunnableConfig:
    return {
        "configurable": {
            "thread_id": run_id,
            "emit": emit,
            "principal": principal,
            "eval_mode": eval_mode,
        },
        "recursion_limit": RECURSION_LIMIT,
    }


def _traced(name: str, fn: Any) -> Any:
    """One span per node (`agent.<node>`), so a trace shows guard → plan → tools → verify with
    the LLM calls nested inside the step that made them."""

    async def node(state: AgentState, config: RunnableConfig) -> Any:
        with get_tracer("filing_analyst.agent").start_as_current_span(f"agent.{name}"):
            return await fn(state, config)

    return node


def _abstain_or(target: str) -> Any:
    def route(state: AgentState) -> str:
        return "abstain" if state.get("abstain_reason") else target

    return route


def build_graph(
    deps: AgentDeps, checkpointer: BaseCheckpointSaver[Any] | None
) -> CompiledStateGraph[AgentState, Any, AgentState, AgentState]:
    nodes = make_nodes(deps)
    g: StateGraph[AgentState, Any, AgentState, AgentState] = StateGraph(AgentState)
    for name, fn in {**nodes, **make_approval_nodes(deps)}.items():
        g.add_node(name, _traced(name, fn))
    g.add_edge(START, "input_guard")
    g.add_conditional_edges("input_guard", _abstain_or("contextualize"))
    g.add_edge("contextualize", "plan")
    g.add_conditional_edges("plan", _abstain_or("act"))
    g.add_conditional_edges("act", lambda s: s.get("route", "answer"))
    g.add_conditional_edges(
        "tools",
        lambda s: {"approval": "request_approval"}.get(
            s.get("route", "act"), s.get("route", "act")
        ),
    )
    g.add_conditional_edges("request_approval", _abstain_or("await_approval"))
    g.add_edge("await_approval", "abstain")
    g.add_conditional_edges("answer", _abstain_or("verify"))
    g.add_conditional_edges("verify", _abstain_or("respond"))
    g.add_edge("respond", END)
    g.add_edge("abstain", END)
    return g.compile(checkpointer=checkpointer)
