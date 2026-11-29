"""RLT-01: simulated KMS DNS; no real DNS changes."""
import asyncio
import socket
import time
from unittest.mock import patch

from starlette.requests import Request
from app.auth.network_guard import allowed_peer


def test_dns_latency_budget(monkeypatch):
    monkeypatch.setenv("KMS_NETWORK_GUARD", "required")

    async def scenario():
        request = Request({"type": "http", "path": "/health/ready",
                           "headers": [], "client": ("172.19.0.2", 1234)})
        calls = []

        async def resolve(name, *args, **kwargs):
            calls.append(name)
            await asyncio.sleep(0.1)
            return [(socket.AF_INET, socket.SOCK_STREAM, 0, "",
                     ("172.19.0.2", 0))]

        loop = asyncio.get_running_loop()
        with patch.object(loop, "getaddrinfo", side_effect=resolve):
            assert await allowed_peer(request)
            assert calls == ["api-gateway", "supervisor"]

        async def delayed(*args, **kwargs):
            await asyncio.sleep(1.3)
            return []

        start = time.monotonic()
        with patch.object(loop, "getaddrinfo", side_effect=delayed):
            assert not await allowed_peer(request)
        elapsed = time.monotonic() - start
        assert 0.9 <= elapsed <= 1.5
        print({"id": "RLT-01.4", "kms_dns_elapsed_ms": elapsed * 1000,
               "simulated": True})

        with patch.object(loop, "getaddrinfo", side_effect=OSError("DNS")):
            assert not await allowed_peer(request)

    asyncio.run(scenario())
