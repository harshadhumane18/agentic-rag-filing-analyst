from pathlib import Path
from typing import Any

import pytest

from filing_analyst.llm.config import LlmConfig, load_llm_config

CONFIG_YAML = """
providers:
  groq: {base_url: "https://groq.test/openai/v1", api_key_env: GROQ_API_KEY, allows_private: true}
  gemini: {base_url: "https://gemini.test/v1beta/openai", api_key_env: GEMINI_API_KEY, allows_private: false}
  openrouter: {base_url: "https://or.test/api/v1", api_key_env: OPENROUTER_API_KEY, allows_private: false}
  ollama: {base_url: "http://ollama.test:11434/v1", api_key_env: null, allows_private: true}
roles:
  reasoning:
    - {provider: groq, model: big}
    - {provider: gemini, model: flash}
    - {provider: openrouter, model: big-free}
    - {provider: ollama, model: small}
  fast:
    - {provider: groq, model: small}
    - {provider: ollama, model: small}
prices:
  groq/big: {input_per_mtok: 1.0, output_per_mtok: 2.0}
"""


@pytest.fixture
def cfg(tmp_path: Path) -> LlmConfig:
    p = tmp_path / "llm.yaml"
    p.write_text(CONFIG_YAML)
    return load_llm_config(p)


def tool_body(arguments: Any = '{"city": "Pune"}', usage: Any = "default") -> dict[str, Any]:
    body: dict[str, Any] = {
        "choices": [
            {
                "message": {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [
                        {
                            "id": "call_1",
                            "type": "function",
                            "function": {"name": "get_weather", "arguments": arguments},
                        }
                    ],
                },
                "finish_reason": "tool_calls",
            }
        ]
    }
    if usage == "default":
        body["usage"] = {"prompt_tokens": 50, "completion_tokens": 12}
    return body


def text_body(content: str, usage: Any = "default") -> dict[str, Any]:
    body: dict[str, Any] = {
        "choices": [{"message": {"role": "assistant", "content": content}, "finish_reason": "stop"}]
    }
    if usage == "default":
        body["usage"] = {"prompt_tokens": 5, "completion_tokens": 1}
    return body
