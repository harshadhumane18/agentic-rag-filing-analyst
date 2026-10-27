"""Debug helper: run one question through the agent (eval mode) and print every event."""

import asyncio
import json
import os
import sys
from typing import Any
from uuid import uuid4

from langgraph.checkpoint.memory import InMemorySaver

from filing_analyst.agent.factory import build_agent_deps
from filing_analyst.agent.graph import build_graph, run_config
from filing_analyst.config import get_settings
from filing_analyst.db.engine import make_engine, make_sessionmaker
from filing_analyst.llm.client import build_llm_client
from filing_analyst.llm.config import RouteConfig


async def main(question: str) -> None:
    s = get_settings()
    engine = make_engine(os.environ["FA_DB_APP_URL_EVAL"])
    sm = make_sessionmaker(engine)
    llm = build_llm_client(s, sm)
    deps = build_agent_deps(s, sm, llm, sec=None)
    deps = deps.__class__(
        **{
            **deps.__dict__,
            "chat_kwargs": {"pin": RouteConfig(provider="ollama", model="qwen2.5:7b-instruct")},
        }
    )

    async def emit(kind: str, **p: Any) -> None:
        print(kind, json.dumps(p, default=str)[:400])

    out = await build_graph(deps, InMemorySaver()).ainvoke(
        {"question": question, "history": [], "eval_mode": True},
        run_config(str(uuid4()), emit, None, True),
    )
    print("USAGE", out.get("usage"))
    await llm.aclose()
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1]))
