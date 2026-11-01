"""Typed tool registry (spec 8.1/8.2): an allowlist with validated arguments and side-effect flags.

The LLM only ever sees `specs()`; every call goes through `call()`, which validates arguments
against the tool's model and turns any failure into a `ToolResult(ok=False)` the agent can read.
"""

import asyncio
import logging
import random
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from langgraph.errors import GraphBubbleUp
from pydantic import BaseModel, ValidationError
from sqlalchemy.exc import InterfaceError, OperationalError

from filing_analyst.agent.state import Evidence
from filing_analyst.auth.principal import Principal
from filing_analyst.llm.types import ToolSpec

log = logging.getLogger(__name__)

if TYPE_CHECKING:
    from filing_analyst.agent.deps import AgentDeps

SUMMARY_LIMIT = 4_000
ATTEMPTS = 3
BACKOFF_S = 0.5


class TransientToolError(Exception):
    """A failure worth retrying (sandbox restarting, dropped DB connection)."""


@dataclass(frozen=True)
class ToolContext:
    principal: Principal | None
    evidence: dict[str, Evidence]  # gathered so far in this run, by id
    deps: "AgentDeps"


@dataclass(frozen=True)
class ToolResult:
    ok: bool
    summary: str  # shown to the LLM as untrusted data
    evidence: list[Evidence] = field(default_factory=list)  # ids assigned by the agent
    error: str | None = None


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    args_model: type[BaseModel]
    side_effect: bool
    run: Callable[[ToolContext, Any], Awaitable[ToolResult]]

    def spec(self) -> ToolSpec:
        schema = self.args_model.model_json_schema()
        schema.pop("title", None)
        return ToolSpec(name=self.name, description=self.description, parameters=schema)


class Registry:
    def __init__(self, tools: list[Tool]) -> None:
        self._tools = {t.name: t for t in tools}
        self.sleep: Callable[[float], Awaitable[None]] = asyncio.sleep

    def specs(self) -> list[ToolSpec]:
        return [t.spec() for t in self._tools.values()]

    def get(self, name: str) -> Tool:
        return self._tools[name]

    def has(self, name: str) -> bool:
        return name in self._tools

    def parse(self, name: str, raw: dict[str, Any]) -> BaseModel:
        return self._tools[name].args_model.model_validate(raw)

    async def call(self, name: str, raw: dict[str, Any], ctx: ToolContext) -> ToolResult:
        tool = self._tools.get(name)
        if tool is None:
            return ToolResult(ok=False, summary="", error=f"unknown tool {name!r}")
        try:
            args = tool.args_model.model_validate(raw)
        except ValidationError as exc:
            fields = ", ".join(".".join(map(str, e["loc"])) for e in exc.errors())
            return ToolResult(ok=False, summary="", error=f"invalid arguments: {fields}")
        for attempt in range(ATTEMPTS):
            try:
                result = await tool.run(ctx, args)
                break
            except (TransientToolError, OperationalError, InterfaceError):
                if attempt == ATTEMPTS - 1:
                    # the details go to the log only: the error is shown in the agent's steps
                    log.warning(
                        "tool %s unavailable after %d attempts", name, ATTEMPTS, exc_info=True
                    )
                    return ToolResult(
                        ok=False, summary="", error=f"{name} unavailable after {ATTEMPTS} attempts"
                    )
                await self.sleep(BACKOFF_S * 2**attempt * (1 + random.random()))  # noqa: S311
            except GraphBubbleUp:  # LangGraph control flow (an interrupt), not a failure
                raise
            except Exception:  # a bug in one tool: the agent carries on without it (M11)
                log.exception("tool %s failed", name)
                return ToolResult(ok=False, summary="", error=f"{name} failed")
        return ToolResult(result.ok, result.summary[:SUMMARY_LIMIT], result.evidence, result.error)
