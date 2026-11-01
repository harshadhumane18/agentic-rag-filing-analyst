"""Cross-site request refusal (M10 10.8).

The session cookie is SameSite=Lax, which still lets some cross-site requests carry it. For any
state-changing method that carries the cookie, the browser's own Fetch Metadata decides
(Sec-Fetch-Site must be same-origin or none); older browsers without it are judged by Origin.
A request with neither header isn't from a browser page, and requests without the cookie (an
API key, a login) can't ride a victim's session at all.
"""

import json
from collections.abc import Awaitable, Callable, MutableMapping
from typing import Any

Scope = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[MutableMapping[str, Any]]]
Send = Callable[[MutableMapping[str, Any]], Awaitable[None]]
ASGIApp = Callable[[Scope, Receive, Send], Awaitable[None]]

UNSAFE = {"POST", "PUT", "PATCH", "DELETE"}


class OriginCheckMiddleware:
    def __init__(self, app: ASGIApp, allowed_origins: list[str], cookie_names: set[str]) -> None:
        self.app, self.allowed = app, {o.rstrip("/") for o in allowed_origins}
        self.cookies = cookie_names

    def _has_session_cookie(self, headers: dict[bytes, bytes]) -> bool:
        raw = headers.get(b"cookie", b"").decode("latin-1")
        names = {part.split("=", 1)[0].strip() for part in raw.split(";") if "=" in part}
        return bool(names & self.cookies)

    def _cross_site(self, headers: dict[bytes, bytes]) -> bool:
        site = headers.get(b"sec-fetch-site")
        if site is not None:
            return site.decode() not in ("same-origin", "none")
        origin = headers.get(b"origin")
        return origin is not None and origin.decode().rstrip("/") not in self.allowed

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope.get("method") in UNSAFE:
            headers = dict(scope.get("headers") or [])
            if self._has_session_cookie(headers) and self._cross_site(headers):
                body = json.dumps(
                    {
                        "error": {
                            "code": "cross_site_request",
                            "message": "Cross-site requests can't use your session.",
                        }
                    }
                ).encode()
                await send(
                    {
                        "type": "http.response.start",
                        "status": 403,
                        "headers": [(b"content-type", b"application/json")],
                    }
                )
                await send({"type": "http.response.body", "body": body})
                return
        await self.app(scope, receive, send)
