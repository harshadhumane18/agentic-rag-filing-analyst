"""OpenAI-compatible Chat Completions adapter (Groq, Gemini, OpenRouter, Ollama)."""

import json
import re
import time
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any

import httpx

from filing_analyst.llm.config import ProviderConfig
from filing_analyst.llm.errors import ErrorKind, ProviderError
from filing_analyst.llm.types import ChatRequest, ChatResponse, Message, ToolCall, Usage


def _retry_after(value: str | None) -> float | None:
    if not value:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        pass
    try:
        when = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    return max(0.0, (when - datetime.now(UTC)).total_seconds())


# Provider-side 4xx codes that mean "this model can't serve this request" (fall back, don't retry).
_UNSUPPORTED_CODES = frozenset(
    {"tool_use_failed", "model_decommissioned", "model_not_found", "context_length_exceeded"}
)


_DURATION = re.compile(
    r"(?:(\d+(?:\.\d+)?)h)?(?:(\d+(?:\.\d+)?)m(?!s))?(?:(\d+(?:\.\d+)?)s)?(?:(\d+(?:\.\d+)?)ms)?$"
)


def _seconds(value: str | None) -> float | None:
    if not value:
        return None
    try:
        return float(value)
    except ValueError:
        pass
    m = _DURATION.match(value.strip())
    if not m or not any(m.groups()):
        return None
    h, mi, se, ms = (float(g) if g else 0.0 for g in m.groups())
    return h * 3600 + mi * 60 + se + ms / 1000


def _int(value: str | None) -> int | None:
    try:
        return int(value) if value is not None else None
    except ValueError:
        return None


def parse_rate_limit(headers: httpx.Headers) -> tuple[int | None, int | None, float | None] | None:
    """(remaining requests, remaining tokens, seconds until tokens reset) from the OpenAI-style
    headers Groq and others send; None when the provider sends none."""
    req = _int(headers.get("x-ratelimit-remaining-requests"))
    tok = _int(headers.get("x-ratelimit-remaining-tokens"))
    if req is None and tok is None:
        return None
    return req, tok, _seconds(headers.get("x-ratelimit-reset-tokens"))


def _error_code(resp: httpx.Response) -> str:
    """Only the provider's error code/type, never the body text: error bodies can echo private
    prompts or model output (e.g. Groq's failed_generation), and details reach logs."""
    try:
        err = resp.json().get("error")
    except (ValueError, AttributeError):
        return ""
    if isinstance(err, dict):
        code = err.get("code") or err.get("type") or err.get("status") or ""
        return str(code)[:64]
    return ""


def _message_payload(m: Message) -> dict[str, Any]:
    out: dict[str, Any] = {"role": m.role}
    if m.content is not None:
        out["content"] = m.content
    if m.tool_calls:
        out["tool_calls"] = [
            {
                "id": tc.id,
                "type": "function",
                "function": {"name": tc.name, "arguments": json.dumps(tc.arguments)},
            }
            for tc in m.tool_calls
        ]
    if m.tool_call_id is not None:
        out["tool_call_id"] = m.tool_call_id
    return out


def build_payload(
    model: str, req: ChatRequest, *, reasoning_effort: bool = False, json_schema: bool = False
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "model": model,
        "temperature": req.temperature,
        "messages": [_message_payload(m) for m in req.messages],
    }
    if req.max_tokens is not None:
        payload["max_tokens"] = req.max_tokens
    if req.tools:
        payload["tools"] = [
            {
                "type": "function",
                "function": {
                    "name": t.name,
                    "description": t.description,
                    "parameters": t.parameters,
                },
            }
            for t in req.tools
        ]
    if req.tool_choice is not None:
        payload["tool_choice"] = req.tool_choice
    if req.response_format == "json_object" and json_schema and req.json_schema is not None:
        payload["response_format"] = {
            "type": "json_schema",
            "json_schema": {"name": "output", "schema": req.json_schema, "strict": False},
        }
    elif req.response_format == "json_object":
        payload["response_format"] = {"type": "json_object"}
    if reasoning_effort and req.reasoning_effort is not None:
        payload["reasoning_effort"] = req.reasoning_effort
    return payload


class OpenAICompatProvider:
    def __init__(
        self,
        cfg: ProviderConfig,
        api_key: str | None,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.cfg = cfg
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self._http = httpx.AsyncClient(
            base_url=cfg.base_url.rstrip("/") + "/",
            headers=headers,
            timeout=cfg.timeout_s,
            transport=transport,
        )

    @property
    def name(self) -> str:
        return self.cfg.name

    async def aclose(self) -> None:
        await self._http.aclose()

    async def chat(self, model: str, req: ChatRequest) -> ChatResponse:
        started = time.perf_counter()
        try:
            resp = await self._http.post(
                "chat/completions",
                json=build_payload(
                    model,
                    req,
                    reasoning_effort=self.cfg.reasoning_effort,
                    json_schema=self.cfg.json_schema,
                ),
            )
        except httpx.TimeoutException as exc:
            raise ProviderError(self.name, ErrorKind.TIMEOUT, detail=type(exc).__name__) from exc
        except httpx.TransportError as exc:
            raise ProviderError(self.name, ErrorKind.CONNECTION, detail=type(exc).__name__) from exc
        except httpx.HTTPError as exc:  # e.g. DecodingError: treat as a broken response
            raise ProviderError(self.name, ErrorKind.MALFORMED, detail=type(exc).__name__) from exc
        latency_ms = int((time.perf_counter() - started) * 1000)
        if resp.status_code >= 400:
            raise self._http_error(resp)
        try:
            body = resp.json()
        except ValueError as exc:
            raise ProviderError(
                self.name, ErrorKind.MALFORMED, 200, detail="non-JSON body"
            ) from exc
        parsed = self.parse_response(self.name, model, body, latency_ms)
        limits = parse_rate_limit(resp.headers)
        return parsed.model_copy(update={"rate_limit": limits}) if limits else parsed

    def _http_error(self, resp: httpx.Response) -> ProviderError:
        status = resp.status_code
        code = _error_code(resp)
        if status == 429:
            return ProviderError(
                self.name,
                ErrorKind.RATE_LIMITED,
                status,
                _retry_after(resp.headers.get("retry-after")),
                detail=code,
            )
        if status >= 500:
            return ProviderError(self.name, ErrorKind.SERVER, status, detail=code)
        if status in (401, 403):
            return ProviderError(self.name, ErrorKind.AUTH, status, detail=code)
        if status in (404, 413) or code in _UNSUPPORTED_CODES:
            return ProviderError(self.name, ErrorKind.UNSUPPORTED, status, detail=code)
        return ProviderError(self.name, ErrorKind.BAD_REQUEST, status, detail=code)

    @staticmethod
    def parse_response(provider: str, model: str, body: Any, latency_ms: int) -> ChatResponse:
        def bad(detail: str) -> ProviderError:
            return ProviderError(provider, ErrorKind.MALFORMED, 200, detail=detail)

        choices = body.get("choices") if isinstance(body, dict) else None
        if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
            raise bad("missing choices")
        message = choices[0].get("message")
        if not isinstance(message, dict):
            raise bad("message is not an object")
        raw_calls = message.get("tool_calls") or []
        if not isinstance(raw_calls, list):
            raise bad("tool_calls is not a list")
        calls: list[ToolCall] = []
        for tc in raw_calls:
            fn = tc.get("function") if isinstance(tc, dict) else None
            if not isinstance(fn, dict) or not isinstance(fn.get("name"), str) or not fn["name"]:
                raise bad("tool call is not a named function")
            args = fn.get("arguments", "{}")
            if isinstance(args, str):
                try:
                    args = json.loads(args or "{}")
                except json.JSONDecodeError as exc:
                    raise bad("tool arguments are not JSON") from exc
            if not isinstance(args, dict):
                raise bad("tool arguments are not an object")
            calls.append(
                ToolCall(id=str(tc.get("id") or fn["name"]), name=fn["name"], arguments=args)
            )
        content = message.get("content")
        if content is not None and not isinstance(content, str):
            raise bad("content is not a string")
        if not content and not calls:
            raise bad("empty response: no content and no tool calls")
        finish = choices[0].get("finish_reason")
        if finish is not None and not isinstance(finish, str):
            raise bad("finish_reason is not a string")
        raw_usage = body.get("usage")
        usage = None
        if (
            isinstance(raw_usage, dict)
            and isinstance(raw_usage.get("prompt_tokens"), int)
            and isinstance(raw_usage.get("completion_tokens"), int)
        ):
            usage = Usage(
                input_tokens=raw_usage["prompt_tokens"],
                output_tokens=raw_usage["completion_tokens"],
            )
        return ChatResponse(
            content=content,
            tool_calls=calls,
            finish_reason=finish,
            usage=usage,
            provider=provider,
            model=model,
            latency_ms=latency_ms,
        )
