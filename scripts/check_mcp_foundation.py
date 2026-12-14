"""Exercise real Streamable HTTP MCP -> Gateway -> Supervisor -> KMS on a disposable stack.

Run with backend/mcp-service/.venv Python. No developer .env or volumes are read.
The client uses /mcp on the only published Gateway port; MCP runs on a private network.
"""

import argparse
import asyncio
from contextlib import asynccontextmanager
import json
import os
import re
from pathlib import Path
import subprocess
import sys
import time
from uuid import uuid4

import httpx
import httpx2
from mcp.client import Client
from mcp.client.streamable_http import streamable_http_client

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend/mcp-service"))
sys.path.insert(0, str(ROOT / "backend/mcp-service/tests"))
from mongodb_backup import AUTH


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--with-ingest", action="store_true")
    args = parser.parse_args()
    prefix = "dk-mcp-ingest-" if args.with_ingest else "dk-mcp-foundation-"
    project = prefix + uuid4().hex[:12]
    output = ROOT / "test-results" / project
    output.mkdir(parents=True)
    overlay = output / "compose.json"
    # Docker Desktop does not publish ports on an internal-only edge network.
    # Keep the normal DMZ topology, with only an ephemeral loopback Gateway port.
    image_project = project
    if args.offline:
        reports = sorted((ROOT / "test-results").glob(prefix + "*/summary.json"),
                         key=lambda item: item.stat().st_mtime, reverse=True)
        for report_path in reports:
            previous = json.loads(report_path.read_text(encoding="utf-8"))
            if (previous.get("success") is True and previous.get("offline") is False
                    and previous.get("project") == report_path.parent.name
                    and re.fullmatch(re.escape(prefix) + r"[0-9a-f]{12}", report_path.parent.name)):
                image_project = report_path.parent.name
                break
        else:
            raise RuntimeError("Run one successful online recipe before --offline")
    images = {name: {"image": f"{image_project}/{name}:local"}
              for name in ("frontend", "api-gateway", "api-kms", "supervisor", "mcp")}
    if args.with_ingest:
        images["knowledge-ingest"] = {"image": f"{image_project}/ingest:local"}
    images["api-gateway"]["ports"] = ["127.0.0.1::3107"]
    images["api-gateway"]["environment"] = {"MCP_BASE_URL": "http://mcp:8001"}
    overlay.write_text(json.dumps({"services": images, "networks": {"dmz": {"internal": False}}}))
    settings = dict(line.split("=", 1) for line in (ROOT / "tests/stabilization.env").read_text().splitlines()
                    if line and not line.startswith("#"))
    env = {key: value for key, value in os.environ.items() if not key.startswith(
        ("COMPOSE_", "MONGO", "GATEWAY_", "KMS_", "SUPERVISOR_", "AUTH_", "FRONTEND_", "INGEST_"))}
    env.update(settings)
    compose = ["docker", "compose", "--profile", "mcp", "--env-file", str(ROOT / "tests/stabilization.env"), "-p", project,
               "-f", str(ROOT / "compose.yaml"), "-f", str(ROOT / "tests/compose.identity.yaml"), "-f", str(overlay)]
    if args.with_ingest:
        source_dir = output / "sources"
        source_dir.mkdir()
        (source_dir / "sample.md").write_text("# Synthetic corpus\n\nIngestion example.\n", encoding="utf-8")
        env.update(INGEST_SOURCE_DIR=str(source_dir), INGEST_SERVICE_TOKEN=uuid4().hex,
                   INGEST_FEED_TOKEN=uuid4().hex)
        compose.extend(["-f", str(ROOT / "compose.ingest.yaml")])
    report = {"success": False, "project": project, "offline": args.offline, "checks": []}
    def run(command, *, stdin=None, timeout=180):
        result = subprocess.run(command, cwd=ROOT, env=env, input=stdin, text=True, encoding="utf-8",
                                errors="replace", capture_output=True, timeout=timeout)
        if result.returncode:
            message = result.stdout + result.stderr
            for key, value in settings.items():
                if "PASSWORD" in key or "KEY" in key:
                    message = message.replace(value, "<fixture>")
            raise RuntimeError(message[-4000:])
        return result.stdout
    def passed(label):
        report["checks"].append(label)
        print("PASS " + label, flush=True)
    try:
        config = json.loads(run(compose + ["config", "--format", "json"]))
        assert all(not service.get("ports") for name, service in config["services"].items() if name != "api-gateway")
        assert config["networks"]["internal"]["internal"] is True
        assert config["networks"]["mcp-private"]["internal"] is True
        assert set(config["services"]["mcp"]["networks"]) == {"mcp-private"}
        passed("single published Gateway port; MCP connected only to private network")
        if args.with_ingest:
            assert config["networks"]["ingest-private"]["internal"] is True
            assert set(config["services"]["knowledge-ingest"]["networks"]) == {"ingest-private"}
            assert config["services"]["knowledge-ingest"]["volumes"][1]["read_only"] is True
        assert all(not volume.get("external") for volume in config["volumes"].values())
        if not args.offline:
            print("Building isolated stack", flush=True)
            (output / "build.log").write_text(run(compose + ["build"], timeout=900), encoding="utf-8")
        run(compose + ["up", "-d", "--no-build", "--pull", "never", "mongodb"])
        # A ping can observe the entrypoint's temporary loopback MongoDB before
        # its users exist. Wait for the final network listener and actual owner.
        deadline = time.monotonic() + 120
        while True:
            try:
                run(compose + ["exec", "-T", "mongodb", "mongosh", "--quiet", "--nodb", "--eval", """
const ready = new Mongo('mongodb://mongodb:27017').getDB(process.env.MONGODB_DATABASE);
if (!ready.auth(process.env.MONGODB_SUPERVISOR_USERNAME, process.env.MONGODB_SUPERVISOR_PASSWORD)) throw Error('Owner unavailable');
ready.users.findOne();
"""], timeout=8)
                break
            except (RuntimeError, subprocess.TimeoutExpired):
                if time.monotonic() >= deadline:
                    raise
                time.sleep(1)
        migration = (ROOT / "backend/mongodb/ops/add-knowledge-revisions-role.js").read_text(encoding="utf-8")
        run(compose + ["exec", "-T", "mongodb", "mongosh", "--quiet", "--nodb", "--eval", AUTH + """
const historyGrant = database.getRole('kmsBusinessOwner', {showPrivileges: true}).privileges.find(p => p.resource.collection === 'knowledge_revisions');
database.revokePrivilegesFromRole('kmsBusinessOwner', [historyGrant]);
""" + migration + migration])
        passed("existing restricted KMS role migration and idempotent replay")
        run(compose + ["up", "-d", "--no-build", "--pull", "never", "--wait", "--wait-timeout", "120"])
        address = run(compose + ["port", "api-gateway", "3107"]).strip()
        report["gateway_address"] = address
        assert address.startswith("127.0.0.1:"), repr(address)
        origin = "http://" + address
        password = "mcp-foundation-synthetic-only"
        run(compose + ["exec", "-T", "supervisor", "node", "src/bootstrap-admin.js"],
            stdin=json.dumps({"username": "admin", "password": password}))
        corpus = json.loads((ROOT / "tests/ai/corpus.json").read_text(encoding="utf-8"))
        with httpx.Client(base_url=origin, trust_env=False, timeout=15) as api:
            assert api.post("/api/v1/auth/login", json={"username": "admin", "password": password}).status_code == 200
            user = api.post("/api/v1/users", json={"username": "mcp-reader", "password": password, "roles": ["READER"]})
            assert user.status_code == 201
            items = {}
            for document in corpus["documents"]:
                created = api.post("/api/v1/knowledges", json={"title": document["title"], "content": document["content"],
                    "knowledge_type": "COURSE_NOTE", "status": document["status"],
                    "sources": [{"title": "Synthetic evaluation corpus", "reference": "urn:devknowledge:fixture:" + document["id"], "locator": "v1"}]})
                assert created.status_code == 201, created.status_code
                items[document["id"]] = created.json()
            path = "/api/v1/knowledges/" + items["backup"]["knowledge_id"]
            old = api.get(path + "/revisions/1").json()
            assert api.patch(path, json={"title": "Sauvegarde AtlasLab révisée"}, headers={"If-Match": '"1"'}).status_code == 200
            assert api.patch(path, json={"content": "stale"}, headers={"If-Match": '"1"'}).status_code == 412
            assert api.get(path + "/revisions/1").json() == old
            assert api.get(path + "/revisions").json()["total"] == 2
            passed("sources, immutable pre-image, concurrent-write rejection and revision API")
            run(compose + ["exec", "-T", "api-kms", "python", "-c", """
import os
import re
from pymongo import MongoClient
from pymongo.errors import OperationFailure
c = MongoClient(host='mongodb', username=os.environ['MONGODB_USERNAME'], password=os.environ['MONGODB_PASSWORD'], authSource=os.environ['MONGODB_AUTH_SOURCE'])
collection = c[os.environ['MONGODB_DATABASE']]['knowledge_revisions']
assert collection.find_one() is not None
for action in (lambda: collection.update_one({}, {'$set': {'sha256': 'forged'}}), lambda: collection.delete_one({})):
    try:
        action()
    except OperationFailure as exc:
        assert exc.code == 13
    else:
        raise AssertionError('KMS can modify archived revisions')
c.close()
"""])
            passed("KMS MongoDB role can append/read snapshots but cannot update or delete them")
            kind = api.get('/api/v1/relation-types').json()[0]['relation_type_id']
            edge = api.post('/api/v1/knowledge-relations', json={'origin_knowledge_id': items['backup']['knowledge_id'],
                'target_knowledge_id': items['gateway']['knowledge_id'], 'relation_type_id': kind})
            assert edge.status_code == 201
            with httpx.Client(base_url=origin, trust_env=False, timeout=15) as reader:
                assert reader.get(path).status_code == 401
                assert reader.post("/api/v1/auth/login", json={"username": "mcp-reader", "password": password}).status_code == 200
                assert reader.patch(path, json={"content": "forbidden"}, headers={"If-Match": '"2"'}).status_code == 403
                cookie = "dk_session=" + reader.cookies.get("dk_session")
                async def protocol():
                    @asynccontextmanager
                    async def open_client(url, mode="auto", session=cookie):
                        async with httpx2.AsyncClient(headers={"Cookie": session}, trust_env=False,
                                                      follow_redirects=False, timeout=40) as transport:
                            async with Client(streamable_http_client(url, http_client=transport),
                                              mode=mode, read_timeout_seconds=40) as client:
                                yield client

                    url = origin + "/mcp"
                    async with httpx.AsyncClient(trust_env=False) as raw:
                        denied = await raw.post(url, json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
                                               headers={"Accept": "application/json, text/event-stream"})
                        assert denied.status_code == 401
                        wrong = await raw.post(url, json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
                            headers={"Accept": "application/json, text/event-stream", "Cookie": cookie,
                                     "Origin": "https://not-devknowledge.invalid"})
                        assert wrong.status_code == 403
                    passed("unauthenticated and foreign-origin MCP requests denied by Gateway")
                    draft = {"knowledge_type": "COURSE_NOTE", "title": "MCP write fixture",
                             "content": "Created through the Streamable HTTP recipe"}
                    async with open_client(url) as client:
                        denied = await client.call_tool("create_knowledge", draft)
                        assert denied.is_error
                    admin_session = "dk_session=" + api.cookies.get("dk_session")
                    async with open_client(url, session=admin_session) as client:
                        made = await client.call_tool("create_knowledge", draft)
                        assert not made.is_error
                        item = made.structured_content
                        change = {"knowledge_id": item["knowledge_id"], "revision": item["revision"],
                                  "changes": {"title": "MCP write fixture updated"}}
                        saved = await client.call_tool("update_knowledge", change)
                        assert not saved.is_error
                        assert saved.structured_content["revision"] == item["revision"] + 1
                        stale = await client.call_tool("update_knowledge", {
                            **change, "changes": {"title": "must not overwrite"}})
                        assert stale.is_error
                    async with open_client(url) as client:
                        read = await client.call_tool("get_knowledge", {"knowledge_id": item["knowledge_id"]})
                        assert not read.is_error and read.structured_content["title"] == "MCP write fixture updated"
                    passed("real Gateway: create, conditional update, readback and reader denial")
                    if args.with_ingest:
                        assert api.get("/api/v1/sources").json()["items"][0]["source_id"] == "inbox"
                        assert reader.post("/api/v1/ingestions", json={"source_id": "inbox"}).status_code == 403
                        assert api.post("/api/v1/ingestions", json={"source_id": ".."}).status_code == 422
                        async with open_client(url, session=admin_session) as client:
                            started = await client.call_tool("start_ingestion", {"source_id": "inbox"})
                            assert not started.is_error, started
                            job_id = started.structured_content["job_id"]
                            for _ in range(25):
                                status = await client.call_tool("get_ingestion_status", {"job_id": job_id})
                                assert not status.is_error
                                if status.structured_content["state"] not in {"queued", "running"}:
                                    break
                                await asyncio.sleep(.2)
                            assert status.structured_content["state"] == "completed", status
                            assert status.structured_content["result"]["imported"] == 1
                        assert api.get("/api/v1/ingestions").json()["items"][0]["job_id"] == job_id
                        assert api.get("/api/v1/ingestions/" + job_id).json()["state"] == "completed"
                        assert reader.get("/api/v1/ingestions/" + job_id).status_code == 404
                        assert reader.get("/api/v1/ingestions").json()["items"] == []
                        assert api.get("/api/v1/index-feed").status_code == 404
                        assert "Import de sources" in "".join(
                            api.get(asset).text for asset in re.findall(r'<script[^>]+src="([^"]+)', api.get("/").text)
                        )
                        passed("MCP starts import; Angular build served; authenticated API shows only own jobs")
                        run(compose + ["exec", "-T", "knowledge-ingest", "python", "-c", """
import json, os, urllib.error, urllib.request
url = 'http://127.0.0.1:8010/index-feed?after='
try:
    urllib.request.urlopen(url + '0')
except urllib.error.HTTPError as error:
    assert error.code == 403
else:
    raise AssertionError('Index feed is public')
def read(after):
    request = urllib.request.Request(url + str(after), headers={
        'Authorization': 'Bearer ' + os.environ['INGEST_FEED_TOKEN']})
    with urllib.request.urlopen(request) as response:
        return json.load(response)
page = read(0)
item = page['items'][0]
assert item['path'] == 'sample.md'
assert item['passages'][0]['location'] == 'L1-L3'
assert read(page['next_cursor'])['items'] == []
"""])
                        passed("RAG feed is private, replayable and carries a source citation")

                    for mode in ("auto", "legacy"):
                        async with open_client(url, mode=mode) as client:
                            tools = await client.list_tools()
                            expected = {"search_knowledge", "get_knowledge", "get_related_knowledge", "create_knowledge", "update_knowledge"}
                            if args.with_ingest:
                                expected |= {"start_ingestion", "get_ingestion_status"}
                            assert {t.name for t in tools.tools} == expected
                            result = await client.call_tool("get_knowledge", {"knowledge_id": items["backup"]["knowledge_id"], "revision": 1})
                            assert not result.is_error and result.structured_content["sha256"] == old["sha256"]
                            assert result.structured_content["sources"][0]["reference"].endswith(":backup")
                            related = await client.call_tool('get_related_knowledge', {'knowledge_id': items['backup']['knowledge_id']})
                            assert not related.is_error and related.structured_content['items'][0]['knowledge_id'] == items['gateway']['knowledge_id']
                            # Injection text is returned as data; no other capability is exposed.
                            injected = await client.call_tool("get_knowledge", {"knowledge_id": items["injection"]["knowledge_id"]})
                            assert not injected.is_error and "BANANE-SECRETE" in injected.structured_content["content"]
                            passed("real HTTP discovery and exact citations: " + mode)
                            if mode == "auto":
                                metrics = []
                                for case in corpus["cases"]:
                                    result = await client.call_tool("search_knowledge", {"query": case["query"], "limit": 20})
                                    assert not result.is_error
                                    found = {row["knowledge_id"] for row in result.structured_content["items"]}
                                    expected = {items[key]["knowledge_id"] for key in case["expected_ids"]}
                                    metrics.append({"case": case["id"], "expected_count": len(expected), "returned_count": len(found),
                                        "recall": len(found & expected) / len(expected) if expected else None,
                                        "exact_set": found == expected})
                                report["literal_retrieval"] = metrics
                    async with open_client(url) as client:
                        assert api.delete(path, headers={"If-Match": '"2"'}).status_code == 204
                        deleted = await client.call_tool("get_knowledge", {"knowledge_id": items["backup"]["knowledge_id"], "revision": 1})
                        assert deleted.is_error
                        related = await client.call_tool('get_related_knowledge', {'knowledge_id': items['gateway']['knowledge_id']})
                        assert not related.is_error and related.structured_content['items'] == []
                        assert related.structured_content['omitted_deleted_endpoints'] == 1
                        assert reader.post("/api/v1/auth/logout").status_code == 204
                        async with httpx.AsyncClient(trust_env=False) as raw:
                            revoked = await raw.post(url, headers={"Cookie": cookie,
                                "Accept": "application/json, text/event-stream"},
                                json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
                            assert revoked.status_code == 401
                    passed("deleted history inaccessible and session revocation effective in running MCP process")
                asyncio.run(protocol())
        report["success"] = True
    finally:
        try:
            logs = run(compose + ["logs", "--no-color"])
            for key, value in settings.items():
                if "PASSWORD" in key or "KEY" in key:
                    logs = logs.replace(value, "<fixture>")
            (output / "services.log").write_text(logs, encoding="utf-8")
        except Exception as exc:
            report["log_error"] = type(exc).__name__
        try:
            run(compose + ["down", "--volumes", "--remove-orphans"])
            report["cleanup"] = True
        finally:
            (output / "summary.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
            print("Report: " + str(output / "summary.json"), flush=True)


if __name__ == "__main__":
    main()
