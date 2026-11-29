"""PeerClient - the Adapter/Proxy every organisation uses to call another.

Callers write `await peer("ERS").post("/api/v1/collections", json=...)` and do
not care whether the other organisation is in the same process (tests), on
the same host (cloud demo) or on another server. The client:

* signs every request with the caller's HMAC secret,
* applies a timeout and retries transient network failures,
* turns the other side's HTTP errors into a PeerError with the status code.
"""
from __future__ import annotations

import asyncio
import json as _json
from typing import Any

import httpx

from .config import get_settings
from .security import sign_request

_inprocess_app = None


def set_inprocess_app(app) -> None:
    global _inprocess_app
    _inprocess_app = app


class PeerError(Exception):
    def __init__(self, status: int, detail: Any):
        super().__init__(f"{status}: {detail}")
        self.status = status
        self.detail = detail


class PeerClient:
    def __init__(self, caller: str, target: str):
        s = get_settings()
        self.caller = caller
        self.target = target
        self.base = {"GOV": s.gov_url, "EPTC": s.eptc_url, "ERS": s.ers_url}[target]
        self.inprocess = s.peer_mode == "inprocess"

    def _client(self) -> httpx.AsyncClient:
        if self.inprocess:
            prefix = {"GOV": "/gov", "EPTC": "/eptc", "ERS": "/ers"}[self.target]
            return httpx.AsyncClient(transport=httpx.ASGITransport(app=_inprocess_app), base_url=f"http://internal{prefix}", timeout=10)
        return httpx.AsyncClient(base_url=self.base, timeout=10)

    async def request(self, method: str, path: str, json: Any = None, content: bytes | None = None, headers: dict | None = None) -> Any:
        body = content if content is not None else (_json.dumps(json).encode() if json is not None else b"")
        last_exc: Exception | None = None
        for attempt in range(3):
            hdrs = {"Content-Type": "application/json", **(headers or {}), **sign_request(self.caller, method, path, body)}
            try:
                async with self._client() as c:
                    r = await c.request(method, path, content=body, headers=hdrs)
            except httpx.TransportError as exc:  # network problem: back off and retry
                last_exc = exc
                await asyncio.sleep(0.2 * (attempt + 1))
                continue
            if r.status_code >= 400:
                try:
                    detail = r.json().get("detail", r.text)
                except ValueError:
                    detail = r.text
                raise PeerError(r.status_code, detail)
            ctype = r.headers.get("content-type", "")
            return r.json() if "json" in ctype else r.text
        raise PeerError(503, f"{self.target} unreachable: {last_exc}")

    async def get(self, path: str, **kw) -> Any:
        return await self.request("GET", path, **kw)

    async def post(self, path: str, **kw) -> Any:
        return await self.request("POST", path, **kw)


def peer(caller: str, target: str) -> PeerClient:
    return PeerClient(caller, target)
