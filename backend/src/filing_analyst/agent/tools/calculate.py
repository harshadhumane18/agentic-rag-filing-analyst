"""calculate: arithmetic in the sandbox over values that came from SEC evidence (spec 8.2, 9).

Inputs must cite evidence gathered in this run: an XBRL fact, an earlier calculation, or a
number that appears in a filing passage. Team-note figures are refused: a computed number must
be verifiable all the way down.
"""

import ast
import re
from decimal import Decimal

from pydantic import BaseModel, Field

from filing_analyst.agent.calc_expr import CalcError
from filing_analyst.agent.state import Evidence
from filing_analyst.agent.tools.registry import Tool, ToolContext, ToolResult, TransientToolError
from filing_analyst.answers.numbers import written_numbers
from filing_analyst.answers.schema import CalcRef, FactRefModel

_VAR = r"^([a-z][a-z0-9_]{0,19}|E\d+)$"
_EVIDENCE_ATTR = re.compile(r"\b(E\d+)\.value\b")
_EVIDENCE_NAME = re.compile(r"\bE\d+\b")
SMALL = 12  # literal constants up to this (counts, halves, 12 months) or powers of ten are fine


def _typed_figures(expr: str) -> list[str]:
    """Literal numbers that look like data, not arithmetic (e.g. 574785000000, 75022)."""
    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError:
        return []  # the sandbox reports syntax errors
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            v = abs(Decimal(str(node.value)))
            power_of_ten = v > 0 and v == Decimal(10) ** v.log10().to_integral_value()
            if v > SMALL and not power_of_ten:
                out.append(str(node.value))
    return out


class CalcInput(BaseModel):
    evidence_id: str = Field(pattern=r"^E\d+$", description="Evidence id the value comes from.")
    value: str | None = Field(
        default=None, description="The number as written in a filing passage (not for facts)."
    )


class CalcArgs(BaseModel):
    expr: str = Field(
        min_length=1,
        max_length=500,
        description="Use evidence ids as variables, e.g. E1 / E2 * 100 or (E3 - E4) / E4 * 100",
    )
    inputs: dict[str, CalcInput] = Field(
        default={},
        max_length=10,
        description="Only for figures inside a filing passage: {var: {evidence_id, value}}",
    )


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
    # the value must be one whole number of the passage, parsed the same way on both sides
    # (as written: "391.0" is in "$391.0 billion"; scale words aren't applied on either side)
    given = written_numbers(inp.value or "")
    if len(given) != 1:
        raise CalcError("forbidden", f"value for {var!r} must be one number from the passage")
    if given[0] not in set(written_numbers(ev.text)):
        raise CalcError("forbidden", f"value for {var!r} must appear in {inp.evidence_id}")
    return given[0]


async def calculate(ctx: ToolContext, a: CalcArgs) -> ToolResult:
    # Evidence ids are variables in their own right ("E1 / E2"), the natural way to say it.
    expr = _EVIDENCE_ATTR.sub(r"\1", a.expr)
    inputs = dict(a.inputs)
    for eid in _EVIDENCE_NAME.findall(expr):
        inputs.setdefault(eid, CalcInput(evidence_id=eid))
    a = CalcArgs(expr=expr, inputs=inputs)
    typed = _typed_figures(a.expr)
    if typed:
        return ToolResult(
            False,
            "",
            error=f"figures {typed[:3]} are typed into the expression: pass every figure as "
            "an entry in `inputs` (evidence id, plus the value for a filing passage)",
        )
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
