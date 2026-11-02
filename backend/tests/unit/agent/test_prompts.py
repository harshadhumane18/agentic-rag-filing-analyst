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
