"""Prompt versioning (M11 11.9)."""

import pytest

from filing_analyst.agent import nodes
from filing_analyst.agent.prompts import prompt_version
from filing_analyst.llm.types import ToolSpec

TOOLS = [
    ToolSpec(name="b", description="B", parameters={}),
    ToolSpec(name="a", description="A", parameters={}),
]


def test_the_version_is_short_and_stable() -> None:
    v = prompt_version(TOOLS)
    assert len(v) == 12 and int(v, 16) >= 0
    assert prompt_version(list(reversed(TOOLS))) == v  # tool order doesn't matter


def test_a_prompt_change_changes_it(monkeypatch: pytest.MonkeyPatch) -> None:
    v = prompt_version(TOOLS)
    monkeypatch.setattr(nodes, "ANSWER_SYSTEM", nodes.ANSWER_SYSTEM + " Be brief.")
    assert prompt_version(TOOLS) != v


def test_a_tool_spec_change_changes_it() -> None:
    v = prompt_version(TOOLS)
    changed = [TOOLS[0], ToolSpec(name="a", description="A, now different", parameters={})]
    assert prompt_version(changed) != v


def test_the_answer_prompt_asks_for_a_decrease_as_a_signed_number() -> None:
    # The golden set and the grader read a decrease as a negative number ("-5.61 percent");
    # "decreased by 5.61%" alone parses as +5.61 (freeze Task 3: 12 of 12 negative changes lost).
    from filing_analyst.answers.numbers import extract_numbers

    example = nodes.ANSWER_SYSTEM.split("e.g. '")[1].split("'")[0]
    assert "decrease" in example
    assert [n.value for n in extract_numbers(example)][0] < 0
