import asyncio
import json
import unittest

import httpx
import httpx2
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport

from devknowledge_mcp.gateway import Gateway, GatewayError
from devknowledge_mcp.server import create_http_app
from http_support import running_http


ID = "10000000-0000-0000-0000-000000000001"
TOKEN_A = "a" * 64
TOKEN_B = "b" * 64
ORIGIN = "http://127.0.0.1:4200"
RPC = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}


def client_for(url, token):
    def factory(**kwargs):
        kwargs.update(trust_env=False, follow_redirects=False)
        return httpx2.AsyncClient(**kwargs)
    return Client(StreamableHttpTransport(url, headers={"Cookie": "dk_session=" + token},
                                         httpx_client_factory=factory), timeout=40)


class ReadOnlyServerTests(unittest.TestCase):
    def test_create_update_read_and_reject_stale_revision(self):
        async def scenario():
            writes = []
            row = {}
            root = "/api/v1/knowledges"

            async def upstream(request):
                token = request.headers["Cookie"].removeprefix("dk_session=")
                path, method = request.url.path, request.method
                if path == "/api/v1/auth/me":
                    return httpx.Response(200, json={"user_id": token[0], "username": token[0],
                        "roles": ["EDITOR"] if token == TOKEN_A else ["READER"],
                        "permissions": ["knowledge.read", "knowledge.create", "knowledge.update"]
                            if token == TOKEN_A else ["knowledge.read"]})
                if method in {"POST", "PATCH"}:
                    writes.append((token, method, path, request.headers.get("If-Match")))
                    if token != TOKEN_A:
                        return httpx.Response(403, json={"detail": "not allowed"})
                    payload = json.loads(request.content)
                    if method == "POST":
                        self.assertEqual(path, root)
                        self.assertNotIn("If-Match", request.headers)
                        row.update(payload, knowledge_id=ID, revision=1, status="DRAFT")
                        return httpx.Response(201, json=row)
                    self.assertEqual(path, f"{root}/{ID}")
                    if request.headers["If-Match"] != f'"{row["revision"]}"':
                        return httpx.Response(412, json={"detail": "revision changed"})
                    row.update(payload, revision=row["revision"] + 1)
                    return httpx.Response(200, json=row)
                if path == f"{root}/{ID}":
                    return httpx.Response(200, json=row)
                if path == f"{root}/{ID}/revisions/2":
                    return httpx.Response(200, json={"snapshot": row, "sha256": "c" * 64})
                raise AssertionError((method, path))

            payload = {"knowledge_type": "COURSE_NOTE", "title": "Initial title", "content": "Initial content"}
            app = create_http_app(Gateway(ORIGIN, transport=httpx.MockTransport(upstream)))
            async with running_http(app) as url, client_for(url, TOKEN_A) as editor, client_for(url, TOKEN_B) as reader:
                denied = await reader.call_tool("create_knowledge", payload, raise_on_error=False)
                self.assertTrue(denied.is_error)
                self.assertFalse(row)
                created = await editor.call_tool("create_knowledge", payload)
                self.assertEqual(created.structured_content["knowledge_id"], ID)
                revision = created.structured_content["revision"]
                changed = {"knowledge_id": ID, "revision": revision, "changes": {"title": "Updated"}}
                denied = await reader.call_tool("update_knowledge", changed, raise_on_error=False)
                self.assertTrue(denied.is_error)
                self.assertEqual(row["title"], "Initial title")
                updated = await editor.call_tool("update_knowledge", changed)
                self.assertEqual(updated.structured_content["revision"], 2)
                stale = await editor.call_tool("update_knowledge", {
                    **changed, "changes": {"title": "Must not overwrite"}}, raise_on_error=False)
                self.assertTrue(stale.is_error)
                self.assertIn("Revision changed", str(stale))
                reread = await reader.call_tool("get_knowledge", {"knowledge_id": ID})
                self.assertEqual((reread.structured_content["revision"], reread.structured_content["title"]), (2, "Updated"))
                self.assertEqual([x[1] for x in writes], ["POST", "POST", "PATCH", "PATCH", "PATCH"])
                self.assertTrue(all(x[3] == '"1"' for x in writes[2:]))

        asyncio.run(scenario())

    def test_http_protocol_identity_revocation_and_bounds(self):
        async def scenario():
            seen = []
            status = {TOKEN_A: 200, TOKEN_B: 200}
            read_status = 200
            permissions = {TOKEN_A: ["knowledge.read"], TOKEN_B: ["knowledge.read"]}

            async def upstream(request):
                token = request.headers["Cookie"].removeprefix("dk_session=")
                self.assertIn(token, status)
                self.assertEqual(request.method, "GET")
                seen.append((token, request.url.path))
                if request.url.path == "/api/v1/auth/me":
                    if status[token] != 200:
                        return httpx.Response(status[token], json={"detail": "private-backend-error"})
                    return httpx.Response(200, json={"user_id": token[0], "username": token[0], "roles": ["READER"],
                                                "permissions": permissions[token]})
                # Yield so concurrent requests can overlap.
                await asyncio.sleep(0.002)
                if read_status != 200:
                    return httpx.Response(read_status, json={"detail": "private-backend-error"})
                item = {"knowledge_id": ID, "revision": 4, "title": "Guide", "content": token[0] * 15000,
                        "status": "VALIDATED", "sources": []}
                if request.url.path == "/api/v1/knowledge-relations":
                    return httpx.Response(200, json={"items": [{"relation_id": "r1",
                        "relation_type_id": "related", "origin_knowledge_id": ID,
                        "target_knowledge_id": "20000000-0000-0000-0000-000000000002"}], "total": 1})
                if request.url.path.endswith("20000000-0000-0000-0000-000000000002"):
                    return httpx.Response(200, json={**item, "knowledge_id": "20000000-0000-0000-0000-000000000002"})
                if "/revisions/" in request.url.path:
                    return httpx.Response(200, json={"snapshot": item, "sha256": "c" * 64})
                if request.url.path.endswith(ID):
                    return httpx.Response(200, json=item)
                return httpx.Response(200, json={"items": [item], "total": 1})

            app = create_http_app(Gateway(ORIGIN, transport=httpx.MockTransport(upstream)))
            async with running_http(app) as url, httpx.AsyncClient(trust_env=False) as raw:
                async def request(token=None, **extra):
                    headers = {"Accept": "application/json, text/event-stream", **extra}
                    if token:
                        headers["Cookie"] = "dk_session=" + token
                    return await raw.post(url, json=RPC, headers=headers)

                self.assertEqual((await request()).status_code, 401)
                self.assertEqual((await request("bad")).status_code, 401)
                self.assertEqual((await request(Cookie="dk_session=" + TOKEN_A + "; dk_session=" + TOKEN_B)).status_code, 401)
                self.assertEqual((await request(Host="attacker.example", Cookie="dk_session=" + TOKEN_A)).status_code, 421)
                self.assertEqual((await request(TOKEN_A, Origin="https://attacker.example")).status_code, 403)
                self.assertEqual(seen, [])

                async with client_for(url, TOKEN_A) as a, client_for(url, TOKEN_B) as b:
                    tools = await a.list_tools()
                    self.assertEqual({tool.name for tool in tools},
                                     {"search_knowledge", "get_knowledge", "get_related_knowledge",
                                      "create_knowledge", "update_knowledge"})
                    self.assertTrue(all(tool.annotations and tool.annotations.read_only_hint
                                        and not tool.annotations.destructive_hint
                                        and tool.annotations.idempotent_hint
                                        and not tool.annotations.open_world_hint for tool in tools
                                        if tool.name not in {"create_knowledge", "update_knowledge"}))
                    self.assertTrue(all(not tool.annotations.read_only_hint
                                        for tool in tools if tool.name in {"create_knowledge", "update_knowledge"}))
                    search = await a.call_tool("search_knowledge", {"query": "guide"})
                    self.assertFalse(search.is_error)
                    self.assertEqual(search.structured_content["items"][0]["knowledge_id"], ID)
                    related = await a.call_tool("get_related_knowledge", {"knowledge_id": ID})
                    self.assertFalse(related.is_error)
                    self.assertEqual(related.structured_content["items"][0]["relation_id"], "r1")
                    args = {"knowledge_id": ID, "max_chars": 50}
                    first, second = await asyncio.gather(a.call_tool("get_knowledge", args),
                                                         b.call_tool("get_knowledge", args))
                    for result, char in ((first, "a"), (second, "b")):
                        self.assertFalse(result.is_error)
                        self.assertEqual(result.structured_content["content"], char * 50)
                        self.assertEqual(result.structured_content["next_offset"], 50)
                        self.assertEqual(result.structured_content["sha256"], "c" * 64)

                    before = sum(path != "/api/v1/auth/me" for _, path in seen)
                    for name, args in (("search_knowledge", {"query": "guide", "limit": 21}),
                                       ("get_knowledge", {"knowledge_id": "../../users"})):
                        result = await a.call_tool(name, args, raise_on_error=False)
                        self.assertTrue(result.is_error)
                    self.assertEqual(sum(path != "/api/v1/auth/me" for _, path in seen), before)
                    for code in (401, 403, 503):
                        read_status = code
                        result = await a.call_tool("search_knowledge", {"query": "guide"}, raise_on_error=False)
                        self.assertTrue(result.is_error)
                        self.assertNotIn("private-backend-error", str(result))
                    read_status = 200
                    status[TOKEN_A] = 401
                    self.assertEqual((await request(TOKEN_A)).status_code, 401)
                    still_allowed = await b.call_tool("get_knowledge", {"knowledge_id": ID, "max_chars": 1})
                    self.assertEqual(still_allowed.structured_content["content"], "b")
                    permissions[TOKEN_B] = []
                    self.assertEqual((await request(TOKEN_B)).status_code, 403)
                    status[TOKEN_B] = 503
                    self.assertEqual((await request(TOKEN_B)).status_code, 503)

        asyncio.run(scenario())


if __name__ == "__main__":
    unittest.main()
