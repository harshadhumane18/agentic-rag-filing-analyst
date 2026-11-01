"""AST-allowlisted arithmetic over Decimals: the only way an answer's computed numbers are made.

Runs inside the sandbox container (calc/), but is safe on its own: nothing outside the allowlist
is evaluated, and size limits are checked at every step so an expression can't exhaust memory
or time (9**9**9 fails on the outer exponent, not after computing it).
"""

import ast
import decimal
import statistics
from collections.abc import Callable
from decimal import Decimal

MAX_CHARS = 500
MAX_DEPTH = 20
MAX_EXPONENT = 10
MAX_ABS = Decimal("1e18")
_CTX = decimal.Context(prec=28, traps=[decimal.InvalidOperation, decimal.DivisionByZero])


class CalcError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code, self.message = code, message


def _round(x: Decimal, ndigits: Decimal = Decimal(0)) -> Decimal:
    if ndigits != ndigits.to_integral_value() or not 0 <= ndigits <= 10:
        raise CalcError("limit", "round() digits must be an integer 0..10")
    return x.quantize(Decimal(1).scaleb(-int(ndigits)), rounding=decimal.ROUND_HALF_EVEN)


FUNCS: dict[str, Callable[..., Decimal]] = {
    "abs": lambda x: abs(x),
    "round": _round,
    "min": lambda *xs: min(xs),
    "max": lambda *xs: max(xs),
    "sqrt": lambda x: x.sqrt(_CTX),
    "log": lambda x: x.ln(_CTX),
    "exp": lambda x: x.exp(_CTX),
    "mean": lambda *xs: _CTX.divide(sum(xs), Decimal(len(xs))),
    "median": lambda *xs: statistics.median(xs),
}
_BINOPS: dict[type[ast.operator], Callable[[Decimal, Decimal], Decimal]] = {
    ast.Add: lambda a, b: _CTX.add(a, b),
    ast.Sub: lambda a, b: _CTX.subtract(a, b),
    ast.Mult: lambda a, b: _CTX.multiply(a, b),
    ast.Div: lambda a, b: _CTX.divide(a, b),
    ast.Mod: lambda a, b: _CTX.remainder(a, b),
}


def _depth(node: ast.AST) -> int:
    children = list(ast.iter_child_nodes(node))
    return 1 + (max(_depth(c) for c in children) if children else 0)


def _checked(x: Decimal) -> Decimal:
    if not x.is_finite() or abs(x) >= MAX_ABS:
        raise CalcError("limit", f"intermediate value out of range (|x| >= {MAX_ABS})")
    return x


def _eval(node: ast.AST, variables: dict[str, Decimal]) -> Decimal:
    if isinstance(node, ast.Constant) and type(node.value) in (int, float):
        return _checked(Decimal(str(node.value)))
    if isinstance(node, ast.Name):
        if node.id not in variables:
            raise CalcError("unknown_name", f"unknown variable {node.id!r}")
        return variables[node.id]
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub | ast.UAdd):
        v = _eval(node.operand, variables)
        return -v if isinstance(node.op, ast.USub) else v
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Pow):
        base, exponent = _eval(node.left, variables), _eval(node.right, variables)
        if exponent != exponent.to_integral_value() or abs(exponent) > MAX_EXPONENT:
            raise CalcError("limit", f"exponent must be an integer with |n| <= {MAX_EXPONENT}")
        return _checked(_CTX.power(base, int(exponent)))
    if isinstance(node, ast.BinOp) and type(node.op) in _BINOPS:
        a, b = _eval(node.left, variables), _eval(node.right, variables)
        return _checked(_BINOPS[type(node.op)](a, b))
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id in FUNCS
        and not node.keywords
        and node.args
    ):
        args = [_eval(a, variables) for a in node.args]
        try:
            return _checked(Decimal(FUNCS[node.func.id](*args)))
        except TypeError as exc:
            raise CalcError("forbidden", f"bad arguments to {node.func.id}()") from exc
    raise CalcError("forbidden", f"{type(node).__name__} is not allowed")


def evaluate(expr: str, variables: dict[str, Decimal]) -> Decimal:
    if len(expr) > MAX_CHARS:
        raise CalcError("limit", f"expression longer than {MAX_CHARS} characters")
    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError as exc:
        raise CalcError("forbidden", "not a valid arithmetic expression") from exc
    if _depth(tree) > MAX_DEPTH:
        raise CalcError("limit", f"expression nested deeper than {MAX_DEPTH}")
    try:
        return _eval(tree.body, variables)
    except (decimal.InvalidOperation, decimal.DivisionByZero, ZeroDivisionError) as exc:
        raise CalcError("math", "undefined result (division by zero or invalid input)") from exc
