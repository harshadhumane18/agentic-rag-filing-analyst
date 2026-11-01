import json
from typing import Any

import httpx
import pytest
import respx

from filing_analyst.llm.config import LlmConfig
from filing_analyst.llm.errors import ErrorKind, ProviderError
from filing_analyst.llm.provider import OpenAICompatProvider
from filing_analyst.llm.types import ChatRequest, Message, ToolCall, ToolSpec, Usage
from tests.unit.llm.conftest import text_body, tool_body

URL = "https://groq.test/openai/v1/chat/completions"
REQ = ChatRequest(messages=[Message(role="user", content="hi")])


def provider(cfg: LlmConfig) -> OpenAICompatProvider:
    return OpenAICompatProvider(cfg.providers["groq"], "sk-test")


def test_parse_tool_call_and_usage() -> None:
    r = OpenAICompatProvider.parse_response("groq", "m", tool_body(), 12)
    assert r.tool_calls == [ToolCall(id="call_1", name="get_weather", arguments={"city": "Pune"})]
    assert r.usage == Usage(input_tokens=50, output_tokens=12)
    assert (r.provider, r.model, r.latency_ms, r.finish_reason) == ("groq", "m", 12, "tool_calls")


def test_parse_accepts_dict_arguments() -> None:
    r = OpenAICompatProvider.parse_response("p", "m", tool_body(arguments={"city": "Pune"}), 1)
    assert r.tool_calls[0].arguments == {"city": "Pune"}


@pytest.mark.parametrize(
    "body",
    [
        {"choices": []},
        {"nope": 1},
        tool_body(arguments="{not json"),
        tool_body(arguments='"a string"'),
    ],
)
def test_parse_malformed_responses(body: dict[str, Any]) -> None:
    with pytest.raises(ProviderError) as e:
        OpenAICompatProvider.parse_response("p", "m", body, 1)
    assert e.value.kind == ErrorKind.MALFORMED


def test_parse_missing_usage_is_none() -> None:
    assert (
        OpenAICompatProvider.parse_response("p", "m", text_body("hi", usage=None), 1).usage is None
    )


@pytest.mark.parametrize(
    ("status", "headers", "kind", "retry_after"),
    [
        (429, {"Retry-After": "7"}, ErrorKind.RATE_LIMITED, 7.0),
        (429, {}, ErrorKind.RATE_LIMITED, None),
        (503, {}, ErrorKind.SERVER, None),
        (401, {}, ErrorKind.AUTH, None),
        (403, {}, ErrorKind.AUTH, None),
        (400, {}, ErrorKind.BAD_REQUEST, None),
    ],
)
@respx.mock
async def test_http_errors_classified(
    cfg: LlmConfig, status: int, headers: dict[str, str], kind: ErrorKind, retry_after: float | None
) -> None:
    respx.post(URL).mock(return_value=httpx.Response(status, headers=headers, json={"error": "x"}))
    with pytest.raises(ProviderError) as e:
        await provider(cfg).chat("m", REQ)
    assert (e.value.kind, e.value.status, e.value.retry_after_s) == (kind, status, retry_after)


@respx.mock
async def test_retry_after_http_date_parsed(cfg: LlmConfig) -> None:
    respx.post(URL).mock(
        return_value=httpx.Response(429, headers={"Retry-After": "Wed, 21 Oct 2015 07:28:00 GMT"})
    )
    with pytest.raises(ProviderError) as e:
        await provider(cfg).chat("m", REQ)
    assert e.value.retry_after_s == 0.0  # date in the past -> no wait


@respx.mock
async def test_timeout_and_connection_classified(cfg: LlmConfig) -> None:
    respx.post(URL).mock(side_effect=httpx.ReadTimeout("slow"))
    with pytest.raises(ProviderError) as e:
        await provider(cfg).chat("m", REQ)
    assert e.value.kind == ErrorKind.TIMEOUT
    respx.post(URL).mock(side_effect=httpx.ConnectError("down"))
    with pytest.raises(ProviderError) as e:
        await provider(cfg).chat("m", REQ)
    assert e.value.kind == ErrorKind.CONNECTION


@respx.mock
async def test_non_json_200_is_malformed(cfg: LlmConfig) -> None:
    respx.post(URL).mock(return_value=httpx.Response(200, text="<html>oops</html>"))
    with pytest.raises(ProviderError) as e:
        await provider(cfg).chat("m", REQ)
    assert e.value.kind == ErrorKind.MALFORMED


@respx.mock
async def test_request_body_shape(cfg: LlmConfig) -> None:
    route = respx.post(URL).mock(return_value=httpx.Response(200, json=text_body("ok")))
    req = ChatRequest(
        messages=[
            Message(role="system", content="sys"),
            Message(role="assistant", tool_calls=[ToolCall(id="c1", name="f", arguments={"a": 1})]),
            Message(role="tool", tool_call_id="c1", content="42"),
        ],
        tools=[ToolSpec(name="f", description="d", parameters={"type": "object"})],
        tool_choice="auto",
        response_format="json_object",
        max_tokens=50,
    )
    r = await provider(cfg).chat("big", req)
    sent = json.loads(route.calls[0].request.content)
    assert route.calls[0].request.headers["authorization"] == "Bearer sk-test"
    assert sent["model"] == "big" and sent["temperature"] == 0.0 and sent["max_tokens"] == 50
    assert sent["tools"] == [
        {
            "type": "function",
            "function": {"name": "f", "description": "d", "parameters": {"type": "object"}},
        }
    ]
    assert sent["response_format"] == {"type": "json_object"} and sent["tool_choice"] == "auto"
    assert sent["messages"][1]["tool_calls"][0]["function"]["arguments"] == '{"a": 1}'
    assert sent["messages"][2] == {"role": "tool", "tool_call_id": "c1", "content": "42"}
    assert r.content == "ok" and r.latency_ms >= 0


@respx.mock
async def test_no_auth_header_without_key(cfg: LlmConfig) -> None:
    route = respx.post("http://ollama.test:11434/v1/chat/completions").mock(
        return_value=httpx.Response(200, json=text_body("ok"))
    )
    await OpenAICompatProvider(cfg.providers["ollama"], None).chat("small", REQ)
    assert "authorization" not in route.calls[0].request.headers


def _odd(message: Any) -> dict[str, Any]:
    return {"choices": [{"message": message, "finish_reason": "stop"}]}


@pytest.mark.parametrize(
    "body",
    [
        _odd("a string message"),
        _odd({"content": None, "tool_calls": {"not": "a list"}}),
        _odd({"content": None, "tool_calls": ["not a dict"]}),
        _odd({"content": None, "tool_calls": [{"id": "1", "function": "not a dict"}]}),
        _odd({"content": [{"type": "text", "text": "parts"}]}),
        _odd(
            {
                "content": None,
                "tool_calls": [{"id": "1", "function": {"name": 7, "arguments": "{}"}}],
            }
        ),
        {"choices": [{"message": {"content": "x"}, "finish_reason": 5}]},
        _odd({"content": None}),
        _odd({"content": ""}),
    ],
)
def test_unexpected_shapes_are_malformed_not_crashes(body: dict[str, Any]) -> None:  # review I2, M5
    with pytest.raises(ProviderError) as e:
        OpenAICompatProvider.parse_response("p", "m", body, 1)
    assert e.value.kind == ErrorKind.MALFORMED


@pytest.mark.parametrize(
    ("status", "body"),
    [
        (404, {"error": {"code": "model_not_found"}}),
        (413, {"error": {"message": "too large"}}),
        (400, {"error": {"code": "tool_use_failed", "failed_generation": "x"}}),
        (400, {"error": {"code": "model_decommissioned"}}),
    ],
)
@respx.mock
async def test_provider_side_4xx_is_unsupported(
    cfg: LlmConfig, status: int, body: dict[str, Any]
) -> None:  # review I6
    respx.post(URL).mock(return_value=httpx.Response(status, json=body))
    with pytest.raises(ProviderError) as e:
        await provider(cfg).chat("m", REQ)
    assert e.value.kind == ErrorKind.UNSUPPORTED


@respx.mock
async def test_error_body_text_never_in_exception(cfg: LlmConfig) -> None:  # review M6
    respx.post(URL).mock(
        return_value=httpx.Response(
            400,
            json={"error": {"code": "invalid_request", "failed_generation": "PRIVATE-SECRET-42"}},
        )
    )
    with pytest.raises(ProviderError) as e:
        await provider(cfg).chat("m", REQ)
    assert e.value.kind == ErrorKind.BAD_REQUEST
    assert "PRIVATE-SECRET-42" not in str(e.value) and "PRIVATE-SECRET-42" not in e.value.detail
    assert "invalid_request" in e.value.detail


@respx.mock
async def test_reasoning_effort_only_sent_to_providers_that_accept_it(cfg: LlmConfig) -> None:
    route = respx.post(URL).mock(return_value=httpx.Response(200, json=text_body("ok")))
    req = ChatRequest(messages=[Message(role="user", content="hi")], reasoning_effort="low")
    accepts = cfg.providers["groq"].model_copy(update={"reasoning_effort": True})
    await OpenAICompatProvider(accepts, "sk-test").chat("big", req)
    await OpenAICompatProvider(cfg.providers["groq"], "sk-test").chat("big", req)
    await OpenAICompatProvider(accepts, "sk-test").chat("big", REQ)
    sent = [json.loads(c.request.content) for c in route.calls]
    assert sent[0]["reasoning_effort"] == "low"
    assert "reasoning_effort" not in sent[1] and "reasoning_effort" not in sent[2]


SCHEMA = {"type": "object", "properties": {"x": {"type": "integer"}}, "required": ["x"]}


def test_payload_json_schema_when_supported() -> None:
    from filing_analyst.llm.provider import build_payload

    req = ChatRequest(
        messages=[Message(role="user", content="hi")],
        response_format="json_object",
        json_schema=SCHEMA,
    )
    sent = build_payload("m", req, json_schema=True)
    assert sent["response_format"] == {
        "type": "json_schema",
        "json_schema": {"name": "output", "schema": SCHEMA, "strict": False},
    }


def test_payload_falls_back_to_json_object() -> None:
    from filing_analyst.llm.provider import build_payload

    req = ChatRequest(
        messages=[Message(role="user", content="hi")],
        response_format="json_object",
        json_schema=SCHEMA,
    )
    assert build_payload("m", req)["response_format"] == {"type": "json_object"}
