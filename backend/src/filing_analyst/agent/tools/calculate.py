"""calculate: arithmetic in the sandbox over values that came from SEC evidence (spec 8.2, 9).

Inputs must cite evidence gathered in this run: an XBRL fact, an earlier calculation, or a
number that appears in a filing passage. Team-note figures are refused: a computed number must
be verifiable all the way down.
"""

import re
from decimal import Decimal, InvalidOperation

from pydantic import BaseModel, Field

from filing_analyst.agent.calc_expr import CalcError
from filing_analyst.agent.state import Evidence
from filing_analyst.agent.tools.registry import Tool, ToolContext, ToolResult, TransientToolError
from filing_analyst.answers.schema import CalcRef, FactRefModel

_VAR = r"^[a-z][a-z0-9_]{0,19}$"


class CalcInput(BaseModel):
    evidence_id: str = Field(pattern=r"^E\d+$", description="Evidence id the value comes from.")
    value: str | None = Field(
        default=None, description="The number as written in a filing passage (not for facts)."
    )


class CalcArgs(BaseModel):
    expr: str = Field(min_length=1, max_length=500, description="e.g. (a - b) / b * 100")
    inputs: dict[str, CalcInput] = Field(max_length=10)


def _digits(s: str) -> str:
    return re.sub(r"[^\d.]", "", s)


def _resolve(var: str, inp: CalcInput, evidence: dict[str, Evidence]) -> Decimal:
    if not re.match(_VAR, var):
        raise CalcError("forbidden", f"bad variable name {var!r}")
    ev = evidence.get(inp.evidence_id)
    if ev is None:
        raise CalcError("unknown_name", f"{inp.evidence_id} is not evidence from this run")
    if ev.source_kind == "team_note":
        raise CalcError("forbidden", f"{inp.evidence_id} is a team note; use SEC data")
    if isinstance(ev.ref, FactRefModel | CalcRef):
        return ev.ref.value if isinstance(ev.ref, FactRefModel) else ev.ref.result
    if inp.value is None or _digits(inp.value) not in _digits(ev.text) or not _digits(inp.value):
        raise CalcError("forbidden", f"value for {var!r} must appear in {inp.evidence_id}")
    try:
        return Decimal(inp.value.replace(",", "").replace("$", "").strip("() "))
    except InvalidOperation as exc:
        raise CalcError("forbidden", f"value for {var!r} is not a number") from exc


async def calculate(ctx: ToolContext, a: CalcArgs) -> ToolResult:
    try:
        variables = {v: _resolve(v, i, ctx.evidence) for v, i in a.inputs.items()}
        result = await ctx.deps.calc.eval(a.expr, variables)
    except CalcError as exc:
        if exc.code == "unavailable":
            raise TransientToolError(exc.message) from exc
        return ToolResult(False, "", error=f"calculation refused ({exc.code}): {exc.message}")
    ref = CalcRef(
        expr=a.expr, inputs={v: i.evidence_id for v, i in a.inputs.items()}, result=result
    )
    shown = ", ".join(f"{v}={variables[v]}" for v in variables)
    return ToolResult(
        True,
        f"{a.expr} = {result}",
        [Evidence("", ref, f"{a.expr} with {shown} = {result}", "calc")],
    )


TOOL = Tool(
    "calculate",
    "Compute with values from evidence (facts, filing numbers or earlier results). "
    "Never do arithmetic yourself.",
    CalcArgs,
    side_effect=False,
    run=calculate,
)
