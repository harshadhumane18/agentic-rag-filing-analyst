"""The agent's prompt version (M11 11.9): one short hash over everything the model is told.

It covers each system prompt, the structured-output schemas and the tool specs, so a wording
change anywhere shows up as a new version on the run row and in the eval config hash: two eval
runs with different prompts can't be compared as if they were the same system.
"""

import hashlib
import json

from filing_analyst.agent import nodes
from filing_analyst.agent.outputs import DraftOut, PlanOut, RewriteOut
from filing_analyst.llm.types import ToolSpec
from filing_analyst.memory.context import SUMMARY_SYSTEM


def prompt_parts(tools: list[ToolSpec]) -> dict[str, object]:
    return {
        "plan": nodes.PLAN_SYSTEM,
        "act": nodes.ACT_SYSTEM,
        "answer": nodes.ANSWER_SYSTEM,
        "rewrite": nodes.REWRITE_SYSTEM,
        "memory": nodes.MEMORY_NOTE,
        "summary": SUMMARY_SYSTEM,
        "schemas": {m.__name__: m.model_json_schema() for m in (PlanOut, RewriteOut, DraftOut)},
        "tools": sorted((t.model_dump(mode="json") for t in tools), key=lambda t: t["name"]),
    }


def prompt_version(tools: list[ToolSpec]) -> str:
    """12 hex characters; stable across processes (canonical JSON, sorted keys)."""
    canonical = json.dumps(prompt_parts(tools), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()[:12]
