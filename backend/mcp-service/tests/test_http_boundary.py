"""Boundary tests independent of the MCP package and a running network."""

import asyncio
import unittest
from unittest.mock import patch

import httpx

from devknowledge_mcp.gateway import Gateway, GatewayError
from devknowledge_mcp.http_auth import SessionMiddleware
from devknowledge_mcp.session import gateway_origin, session_cookie

ORIGIN = "http://127.0.0.1:4200"
COOKIE = "dk_session=" + "a" * 64


class HTTPBoundaryTests(unittest.TestCase):
    def test_cookie_and_origin_validation(self):
        self.assertEqual(session_cookie(["other=x; " + COOKIE]), COOKIE)
        for headers in ([], ["dk_session=invalid"], [COOKIE, COOKIE],
                        [COOKIE + "; " + COOKIE], ["dk_session=" + "A" * 64]):
            self.assertIsNone(session_cookie(headers))
        for origin in ("http://example.com:4200", "http://localhost:4200",
                       "http://127.0.0.1:4200/path", "http://user:pass@127.0.0.1:4200",
                       "http://127.0.0.1:4200/?x=y"):
            with self.assertRaises(ValueError):
                gateway_origin(origin)

    def test_authentication_boundary(self):
        async def scenario():
            upstream_calls = []
            forwarded = []
            state = {"status": 200, "permissions": ["knowledge.read"]}

            async def upstream(request):
                upstream_calls.append(request.headers["Cookie"])
                self.assertEqual(request.url.path, "/api/v1/auth/me")
                return httpx.Response(state["status"], json={"user_id": "actor", "username": "reader", "roles": ["READER"],
                                       "permissions": state["permissions"], "secret": "backend-only"})

            async def downstream(scope, receive, send):
                forwarded.append(scope["path"])
                await send({"type": "http.response.start", "status": 200, "headers": []})
                await send({"type": "http.response.body", "body": b"OK"})

            gate = Gateway(ORIGIN, transport=httpx.MockTransport(upstream))
            app = SessionMiddleware(downstream, gate)
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                         base_url="http://127.0.0.1:8001") as client:
                self.assertEqual((await client.post("/mcp")).status_code, 401)
                self.assertEqual((await client.post("/mcp", headers=[("Cookie", COOKIE),
                                                                   ("Cookie", COOKIE)])).status_code, 401)
                self.assertEqual(upstream_calls, [])
                response = await client.post("/mcp", headers={"Cookie": COOKIE})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.headers["Cache-Control"], "no-store")
                self.assertEqual(upstream_calls, [COOKIE])
                self.assertEqual(forwarded, ["/mcp"])
                state["permissions"] = []
                self.assertEqual((await client.post("/mcp", headers={"Cookie": COOKIE})).status_code, 403)
                for code in (401, 503, 302):
                    state["status"] = code
                    response = await client.post("/mcp", headers={"Cookie": COOKIE})
                    self.assertEqual(response.status_code, 401 if code == 401 else 503)
                    self.assertNotIn("backend-only", response.text)
                self.assertEqual(forwarded, ["/mcp"])

        asyncio.run(scenario())

    def test_gateway_bounds_and_fail_closed(self):
        async def scenario():
            for response in (httpx.Response(302, headers={"Location": "https://example.com"}),
                             httpx.Response(200, content=b"x" * (1024 * 1024 + 1)),
                             httpx.Response(200, content=b"not-json")):
                gateway = Gateway(ORIGIN, transport=httpx.MockTransport(lambda request: response))
                with patch("devknowledge_mcp.gateway.current_session", return_value=COOKIE):
                    with self.assertRaises(GatewayError):
                        await gateway.get("/api/v1/knowledges")
            def unavailable(request):
                raise httpx.ReadTimeout("sensitive-upstream-context")
            gateway = Gateway(ORIGIN, transport=httpx.MockTransport(unavailable))
            with patch("devknowledge_mcp.gateway.current_session", return_value=COOKIE):
                with self.assertRaises(GatewayError) as caught:
                    await gateway.get("/api/v1/knowledges")
                self.assertNotIn("sensitive", str(caught.exception))
            with patch("devknowledge_mcp.gateway.current_session", return_value=None):
                with self.assertRaises(GatewayError) as caught:
                    await gateway.get("/api/v1/knowledges")
                self.assertEqual(caught.exception.status, 401)

        asyncio.run(scenario())


if __name__ == "__main__":
    unittest.main()
