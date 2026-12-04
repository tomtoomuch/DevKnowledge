import asyncio
import json
from pathlib import Path
import tempfile
import unittest

import httpx
from fastmcp import Client

from devknowledge_mcp.gateway import Gateway, GatewayError
from devknowledge_mcp.server import create_server
from devknowledge_mcp.session import gateway_origin, save_session, load_session


ID = "10000000-0000-0000-0000-000000000001"
TOKEN = "a" * 64
ORIGIN = "http://127.0.0.1:4200"


class ReadOnlyServerTests(unittest.TestCase):
    def test_protocol_discovery_read_revocation_and_bounds(self):
        async def scenario(path):
            seen = []
            state = {"status": 200}
            def upstream(request):
                seen.append(request)
                self.assertEqual(request.headers["Cookie"], "dk_session=" + TOKEN)
                self.assertEqual(request.method, "GET")
                if state["status"] != 200:
                    return httpx.Response(state["status"], json={"detail": "private-backend-error"})
                item = {"knowledge_id": ID, "revision": 4, "title": "Guide", "content": "x" * 15000,
                        "status": "VALIDATED", "sources": []}
                if "/revisions/" in request.url.path:
                    return httpx.Response(200, json={"snapshot": item, "sha256": "b" * 64})
                if request.url.path.endswith(ID):
                    return httpx.Response(200, json=item)
                return httpx.Response(200, json={"items": [item], "total": 1})
            server = create_server(Gateway(ORIGIN, path, transport=httpx.MockTransport(upstream)))
            async with Client(server) as client:
                discovered = await client.list_tools()
                self.assertEqual({tool.name for tool in discovered},
                                 {"search_knowledge", "get_knowledge", "get_related_knowledge"})
                self.assertTrue(all(tool.annotations.read_only_hint for tool in discovered))
                result = await client.call_tool("get_knowledge", {"knowledge_id": ID, "max_chars": 50})
                self.assertFalse(result.is_error)
                data = result.data
                self.assertEqual(data["next_offset"], 50)
                self.assertEqual(data["sha256"], "b" * 64)
                self.assertEqual(data["content"], "x" * 50)
                result = await client.call_tool("search_knowledge", {"query": "guide", "limit": 21}, raise_on_error=False)
                self.assertTrue(result.is_error)
                result = await client.call_tool("get_knowledge", {"knowledge_id": "../../users"}, raise_on_error=False)
                self.assertTrue(result.is_error)
                for code in (401, 403, 503):
                    state["status"] = code
                    result = await client.call_tool("search_knowledge", {"query": "guide"}, raise_on_error=False)
                    self.assertTrue(result.is_error)
                    self.assertNotIn("private-backend-error", str(result))
                self.assertTrue(seen)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "session"
            save_session(path, ORIGIN, TOKEN)
            asyncio.run(scenario(path))

    def test_redirect_size_timeout_and_invalid_session_fail_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "session"
            save_session(path, ORIGIN, TOKEN)
            for response in (httpx.Response(302, headers={"Location": "https://example.com"}),
                             httpx.Response(200, content=b"x" * (1024 * 1024 + 1)),
                             httpx.Response(200, content=b"not-json")):
                async def scenario():
                    gateway = Gateway(ORIGIN, path, transport=httpx.MockTransport(lambda request: response))
                    with self.assertRaises(GatewayError):
                        await gateway.get("/api/v1/knowledges")
                asyncio.run(scenario())
            self.assertEqual(load_session(path, ORIGIN), TOKEN)
            async def timeout_scenario():
                def unavailable(request):
                    raise httpx.ReadTimeout("sensitive-upstream-context")
                gateway = Gateway(ORIGIN, path, transport=httpx.MockTransport(unavailable))
                with self.assertRaises(GatewayError) as caught:
                    await gateway.get("/api/v1/knowledges")
                self.assertNotIn("sensitive", str(caught.exception))
            asyncio.run(timeout_scenario())
            with self.assertRaises(ValueError):
                load_session(path, "http://127.0.0.1:4999")
            with self.assertRaises(FileExistsError):
                save_session(path, ORIGIN, TOKEN)

    def test_only_literal_loopback_origins(self):
        for origin in ("http://example.com:4200", "http://localhost:4200", "http://127.0.0.1:4200/path",
                       "http://user:pass@127.0.0.1:4200", "http://127.0.0.1:4200/?x=y",
                       "http://api-gateway:3000"):
            with self.assertRaises(ValueError):
                gateway_origin(origin)
        self.assertEqual(gateway_origin("http://api-gateway:3000", allow_compose_gateway=True),
                         "http://api-gateway:3000")
        for origin in ("https://api-gateway:3000", "http://api-gateway:3001", "http://api-gateway:3000/path"):
            with self.assertRaises(ValueError):
                gateway_origin(origin, allow_compose_gateway=True)


if __name__ == "__main__":
    unittest.main()
