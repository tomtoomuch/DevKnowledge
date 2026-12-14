"""Bounded HTTP client. Never accepts an upstream URL supplied by a tool call."""

import asyncio
import json
import logging
import time

import httpx

from .session import gateway_origin, current_session


class GatewayError(Exception):
    def __init__(self, status: int):
        self.status = status
        super().__init__({401: "Session expired or revoked; sign in again", 403: "Knowledge access denied",
                          404: "Knowledge or revision not found", 409: "Knowledge write conflict",
                          412: "Revision changed; read the knowledge again before modifying it",
                          413: "Request or response too large", 422: "Knowledge payload rejected by Gateway"}
                         .get(status, "DevKnowledge Gateway unavailable"))


class Gateway:
    def __init__(self, origin: str, *, transport=None):
        self.origin = gateway_origin(origin)
        self.transport = transport
        self.slots = asyncio.Semaphore(2)

    async def get(self, path: str, *, params=None) -> dict:
        cookie = current_session()
        if cookie is None:
            raise GatewayError(401)
        return await self._request("GET", path, cookie, params=params)

    async def start_ingestion(self, source_id: str) -> dict:
        return await self._write("POST", "/api/v1/ingestions", payload={"source_id": source_id})

    async def create_knowledge(self, payload: dict) -> dict:
        return await self._write("POST", "/api/v1/knowledges", payload=payload)

    async def update_knowledge(self, knowledge_id, revision: int, changes: dict) -> dict:
        return await self._write("PATCH", f"/api/v1/knowledges/{knowledge_id}",
                                 payload=changes, if_match=f'"{revision}"')

    async def _write(self, method: str, path: str, *, payload: dict, if_match=None) -> dict:
        cookie = current_session()
        if cookie is None:
            raise GatewayError(401)
        return await self._request(method, path, cookie, payload=payload, if_match=if_match)

    async def authorize(self, cookie: str) -> dict:
        principal = await self._request("GET", "/api/v1/auth/me", cookie)
        permissions = principal.get("permissions")
        if (not isinstance(principal.get("user_id"), str) or not principal["user_id"]
                or not isinstance(principal.get("username"), str)
                or not isinstance(principal.get("roles"), list)
                or not isinstance(permissions, list) or not all(isinstance(p, str) for p in permissions)):
            raise GatewayError(503)
        if "knowledge.read" not in permissions:
            raise GatewayError(403)
        return principal

    async def _request(self, method: str, path: str, cookie: str, *, params=None,
                       payload=None, if_match=None) -> dict:
        # Path only comes from the fixed operations in server.py, never tool text.
        if not path.startswith("/api/v1/") or "?" in path or "#" in path:
            raise ValueError("Invalid internal operation")
        headers = {"Cookie": cookie, "Accept": "application/json"}
        if if_match is not None:
            headers["If-Match"] = if_match
        expected = 201 if method == "POST" else 200
        started = time.monotonic()
        status = 503
        try:
            async with asyncio.timeout(15), self.slots:
                async with httpx.AsyncClient(timeout=10, trust_env=False, follow_redirects=False,
                                             transport=self.transport) as client:
                    async with client.stream(method, self.origin + path, params=params,
                                             json=payload, headers=headers) as response:
                        status = response.status_code
                        if status != expected and not (path == "/api/v1/ingestions" and method == "POST" and status == 200):
                            raise GatewayError(status)
                        content = bytearray()
                        async for chunk in response.aiter_bytes():
                            content.extend(chunk)
                            if len(content) > 1024 * 1024:
                                status = 413
                                raise GatewayError(status)
                        data = json.loads(content)
                        if not isinstance(data, dict):
                            raise ValueError("Invalid Gateway response")
                        return data
        except GatewayError:
            raise
        except (ValueError, OSError, httpx.HTTPError, TimeoutError):
            status = 503
            raise GatewayError(503) from None
        finally:
            logging.getLogger("devknowledge.mcp.audit").info(json.dumps({
                "event": "gateway_request", "method": method, "status": status,
                "duration_ms": round((time.monotonic() - started) * 1000),
            }))
