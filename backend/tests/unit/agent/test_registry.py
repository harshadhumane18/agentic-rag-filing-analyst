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


async def test_transient_failures_are_retried_then_reported() -> None:
    from filing_analyst.agent.tools.registry import TransientToolError

    attempts = {"n": 0}

    async def flaky(ctx: ToolContext, args: Any) -> ToolResult:
        attempts["n"] += 1
        if attempts["n"] < 3:
            raise TransientToolError("sandbox restarting")
        return ToolResult(ok=True, summary="ok")

    async def down(ctx: ToolContext, args: Any) -> ToolResult:
        raise TransientToolError("sandbox unreachable")

    reg = Registry(
        [Tool("flaky", "", EchoArgs, False, flaky), Tool("down", "", EchoArgs, False, down)]
    )
    reg.sleep = _no_sleep  # type: ignore[method-assign]
    assert (await reg.call("flaky", {"text": "x"}, CTX)).ok and attempts["n"] == 3
    failed = await reg.call("down", {"text": "x"}, CTX)
    assert not failed.ok and "unavailable after 3 attempts" in (failed.error or "")


async def test_a_crashing_tool_is_reported_without_its_exception_text() -> None:
    async def broken(ctx: ToolContext, args: Any) -> ToolResult:
        raise RuntimeError("password=hunter2 at db-internal:5432")

    async def db_down(ctx: ToolContext, args: Any) -> ToolResult:
        from sqlalchemy.exc import OperationalError

        raise OperationalError("select", {}, Exception("host db-internal:5432 refused"))

    reg = Registry(
        [Tool("broken", "", EchoArgs, False, broken), Tool("db", "", EchoArgs, False, db_down)]
    )
    reg.sleep = _no_sleep  # type: ignore[method-assign]
    for name in ("broken", "db"):
        r = await reg.call(name, {"text": "x"}, CTX)
        assert (
            not r.ok and "db-internal" not in (r.error or "") and "hunter2" not in (r.error or "")
        )


async def _no_sleep(seconds: float) -> None:
    return None
