"""OpenAI-compatible Chat Completions adapter (Groq, Gemini, OpenRouter, Ollama)."""

import json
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


def build_payload(model: str, req: ChatRequest) -> dict[str, Any]:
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
    if req.response_format == "json_object":
        payload["response_format"] = {"type": "json_object"}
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
            resp = await self._http.post("chat/completions", json=build_payload(model, req))
        except httpx.TimeoutException as exc:
            raise ProviderError(self.name, ErrorKind.TIMEOUT, detail=type(exc).__name__) from exc
        except httpx.TransportError as exc:
            raise ProviderError(self.name, ErrorKind.CONNECTION, detail=type(exc).__name__) from exc
        latency_ms = int((time.perf_counter() - started) * 1000)
        if resp.status_code >= 400:
            raise self._http_error(resp)
        try:
            body = resp.json()
        except ValueError as exc:
            raise ProviderError(
                self.name, ErrorKind.MALFORMED, 200, detail="non-JSON body"
            ) from exc
        return self.parse_response(self.name, model, body, latency_ms)

    def _http_error(self, resp: httpx.Response) -> ProviderError:
        status = resp.status_code
        if status == 429:
            return ProviderError(
                self.name,
                ErrorKind.RATE_LIMITED,
                status,
                _retry_after(resp.headers.get("retry-after")),
            )
        if status >= 500:
            return ProviderError(self.name, ErrorKind.SERVER, status)
        if status in (401, 403):
            return ProviderError(self.name, ErrorKind.AUTH, status)
        return ProviderError(self.name, ErrorKind.BAD_REQUEST, status, detail=resp.text[:300])

    @staticmethod
    def parse_response(provider: str, model: str, body: Any, latency_ms: int) -> ChatResponse:
        def bad(detail: str) -> ProviderError:
            return ProviderError(provider, ErrorKind.MALFORMED, 200, detail=detail)

        choices = body.get("choices") if isinstance(body, dict) else None
        if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
            raise bad("missing choices")
        message = choices[0].get("message") or {}
        calls: list[ToolCall] = []
        for tc in message.get("tool_calls") or []:
            fn = tc.get("function") or {}
            args = fn.get("arguments", "{}")
            if isinstance(args, str):
                try:
                    args = json.loads(args or "{}")
                except json.JSONDecodeError as exc:
                    raise bad("tool arguments are not JSON") from exc
            if not isinstance(args, dict) or not fn.get("name"):
                raise bad("tool call is not a named function with object arguments")
            calls.append(
                ToolCall(id=str(tc.get("id") or fn["name"]), name=fn["name"], arguments=args)
            )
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
            content=message.get("content"),
            tool_calls=calls,
            finish_reason=choices[0].get("finish_reason"),
            usage=usage,
            provider=provider,
            model=model,
            latency_ms=latency_ms,
        )
