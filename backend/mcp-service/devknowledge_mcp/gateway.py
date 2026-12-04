"""Bounded HTTP reader. Never accepts an upstream URL supplied by a tool call."""

import asyncio
import json
import logging
from pathlib import Path
import time

import httpx

from .session import gateway_origin, load_session


class GatewayError(Exception):
    def __init__(self, status: int):
        self.status = status
        super().__init__({401: "Session expired or revoked; sign in again", 403: "Knowledge access denied",
                          404: "Knowledge or revision not found", 413: "Response too large; narrow the query"}
                         .get(status, "DevKnowledge Gateway unavailable"))


class Gateway:
    def __init__(self, origin: str, session_file: Path, *, transport=None, allow_compose_gateway: bool = False,
                 compose_gateway_port: int = 3000):
        self.allow_compose_gateway = allow_compose_gateway
        self.compose_gateway_port = compose_gateway_port
        self.origin = gateway_origin(origin, allow_compose_gateway=allow_compose_gateway,
                                     compose_gateway_port=compose_gateway_port)
        self.session_file = session_file
        self.transport = transport
        self.slots = asyncio.Semaphore(2)

    async def get(self, path: str, *, params=None) -> dict:
        # Path only comes from the fixed operations in server.py, never tool text.
        if not path.startswith("/api/v1/") or "?" in path or "#" in path:
            raise ValueError("Invalid internal operation")
        started = time.monotonic()
        status = 503
        try:
            token = load_session(self.session_file, self.origin, allow_compose_gateway=self.allow_compose_gateway,
                                 compose_gateway_port=self.compose_gateway_port)
            async with asyncio.timeout(15), self.slots:
                async with httpx.AsyncClient(timeout=10, trust_env=False, follow_redirects=False,
                                             transport=self.transport) as client:
                    async with client.stream("GET", self.origin + path, params=params,
                                             headers={"Cookie": "dk_session=" + token, "Accept": "application/json"}) as response:
                        status = response.status_code
                        if status != 200:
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
                "event": "gateway_read", "status": status,
                "duration_ms": round((time.monotonic() - started) * 1000),
            }))
