from typing import Any

from pydantic import BaseModel, Field

from filing_analyst.agent.tools.registry import Registry, Tool, ToolContext, ToolResult


class EchoArgs(BaseModel):
    text: str = Field(min_length=1, description="what to echo")
    times: int = Field(default=1, ge=1, le=3)


async def echo(ctx: ToolContext, args: Any) -> ToolResult:
    return ToolResult(ok=True, summary=args.text * args.times)


REG = Registry(
    [
        Tool("echo", "Echo text.", EchoArgs, side_effect=False, run=echo),
        Tool("launch", "Side effect.", EchoArgs, side_effect=True, run=echo),
    ]
)
CTX = ToolContext(principal=None, evidence={}, deps=None)  # type: ignore[arg-type]


def test_specs_follow_arg_models() -> None:
    (spec, _) = REG.specs()
    assert spec.name == "echo" and spec.parameters["required"] == ["text"]
    assert spec.parameters["properties"]["times"]["maximum"] == 3
    assert REG.get("launch").side_effect and not REG.get("echo").side_effect


async def test_call_validates_and_never_raises() -> None:
    assert (await REG.call("echo", {"text": "ab", "times": 2}, CTX)).summary == "abab"
    bad = await REG.call("echo", {"times": 9}, CTX)
    assert not bad.ok and "text" in (bad.error or "")
    unknown = await REG.call("rm_rf", {}, CTX)
    assert not unknown.ok and unknown.error == "unknown tool 'rm_rf'"
