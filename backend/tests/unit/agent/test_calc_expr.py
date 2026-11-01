from decimal import Decimal

import pytest

from filing_analyst.agent.calc_expr import CalcError, evaluate


def test_growth_and_margin() -> None:
    v = {"a": Decimal(391035), "b": Decimal(383285)}
    growth = evaluate("(a - b) / b * 100", v)
    assert abs(growth - Decimal("2.0220")) < Decimal("0.0001")
    assert evaluate("round(a / 1000, 1)", v) == Decimal("391.0")
    assert evaluate("mean(1, 2, 6)", {}) == Decimal(3)
    assert evaluate("max(a, b) - min(a, b)", v) == Decimal(7750)
    assert evaluate("sqrt(16) + abs(-2)", {}) == Decimal(6)


@pytest.mark.parametrize(
    "expr",
    [
        "__import__('os')",
        "().__class__",
        "x.y",
        "open('f')",
        "9**9**9",
        "'a' * 10",
        "(" * 25
        + "1"
        + ")" * 25
        + " + "
        + "+".join(
            ["(1+(1+(1+(1+(1+(1+(1+(1+(1+(1+(1+(1+(1+(1+(1+(1+(1+(1+(1+(1+(1+1))))))))))))))))))))"]
        ),
        "lambda: 1",
        "[1]",
        "a if a else b",
        "2 ** 11",
        "10 ** 20 * 10 ** 20",
        "1 / 0",
        "x" * 501,
    ],
)
def test_rejected_expressions(expr: str) -> None:
    with pytest.raises(CalcError) as e:
        evaluate(expr, {"a": Decimal(1), "b": Decimal(2), "x": Decimal(1)})
    assert e.value.code in {"forbidden", "limit", "math"}


def test_unknown_variable() -> None:
    with pytest.raises(CalcError) as e:
        evaluate("a + c", {"a": Decimal(1)})
    assert e.value.code == "unknown_name"
