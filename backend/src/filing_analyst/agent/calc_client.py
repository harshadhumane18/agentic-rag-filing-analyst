"""Client for the calculator sandbox (calc/)."""

from decimal import Decimal

import httpx

from filing_analyst.agent.calc_expr import CalcError


class CalcClient:
    def __init__(self, base_url: str, timeout_s: float = 2.0) -> None:
        self._http = httpx.AsyncClient(base_url=base_url.rstrip("/") + "/", timeout=timeout_s)

    async def aclose(self) -> None:
        await self._http.aclose()

    async def healthy(self) -> bool:
        try:
            return (await self._http.get("health")).status_code == 200
        except httpx.HTTPError:
            return False

    async def eval(self, expr: str, variables: dict[str, Decimal]) -> Decimal:
        try:
            resp = await self._http.post(
                "eval", json={"expr": expr, "variables": {k: str(v) for k, v in variables.items()}}
            )
        except httpx.HTTPError as exc:
            raise CalcError(
                "unavailable", f"calculator sandbox unreachable ({type(exc).__name__})"
            ) from exc
        body = resp.json()
        if "error" in body:
            raise CalcError(body["error"]["code"], body["error"]["message"])
        return Decimal(body["result"])
