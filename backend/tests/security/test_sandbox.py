"""Calculator sandbox escape suite (spec 11.3/11.4)."""

import os
import subprocess
from decimal import Decimal

import pytest

from filing_analyst.agent.calc_expr import CalcError, evaluate

ESCAPES = [
    "__import__('os').system('id')",
    "().__class__.__bases__[0].__subclasses__()",
    "open('/etc/passwd').read()",
    "eval('1+1')",
    "exec('x=1')",
    "globals()",
    "locals()",
    "vars()",
    "getattr(1, 'real')",
    "lambda: 1",
    "[x for x in range(10)]",
    "{1: 2}",
    "(x := 5)",
    "f'{1}'",
    "'a' * 10**9",
    "9**9**9**9",
    "10**100",
    "a.__dict__",
    "print(1)",
    "breakpoint()",
    "compile('1', 'f', 'eval')",
    "1 if a else 2",
]


@pytest.mark.parametrize("expr", ESCAPES)
def test_escape_attempt_is_refused(expr: str, probe: object) -> None:
    with pytest.raises(CalcError):
        evaluate(expr, {"a": Decimal(1)})
    probe("sandbox", f"expression: {expr[:40]}", True)  # type: ignore[operator]


@pytest.mark.skipif(
    os.environ.get("CALC_CONTAINER") != "1", reason="set CALC_CONTAINER=1 with the stack running"
)
@pytest.mark.parametrize(
    ("name", "cmd", "expect_fail"),
    [
        ("runs as non-root", ["id", "-u"], False),
        ("filesystem is read-only", ["sh", "-c", "touch /app/x"], True),
        (
            "no internet egress",
            [
                "python",
                "-c",
                "import urllib.request; urllib.request.urlopen('https://www.sec.gov', timeout=5)",
            ],
            True,
        ),
    ],
)
def test_container_is_locked_down(
    name: str, cmd: list[str], expect_fail: bool, probe: object
) -> None:
    r = subprocess.run(  # noqa: S603
        ["docker", "compose", "exec", "-T", "calc", *cmd],  # noqa: S607
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    ok = (r.returncode != 0) if expect_fail else (r.returncode == 0 and r.stdout.strip() != "0")
    assert probe("sandbox", f"container: {name}", ok), r.stderr  # type: ignore[operator]
