"""Exercise real stdio MCP -> Gateway -> Supervisor -> KMS on a disposable stack.

Run with backend/mcp-service/.venv Python. No developer .env or volumes are read.
Only the Gateway is published, on an ephemeral loopback port. FastMCP itself
runs in its Compose service through stdio. Always cleans up.
"""

import argparse
import asyncio
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from uuid import uuid4

import httpx
from fastmcp import Client
from fastmcp.client.transports import StdioTransport

ROOT = Path(__file__).resolve().parents[1]
from mongodb_backup import AUTH


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    project = "dk-mcp-foundation-" + uuid4().hex[:12]
    output = ROOT / "test-results" / project
    output.mkdir(parents=True)
    overlay = output / "compose.json"
    # Docker Desktop does not publish ports on an internal-only edge network.
    # Keep the normal DMZ topology, with only an ephemeral loopback Gateway port.
    overlay.write_text(json.dumps({"services": {"api-gateway": {"ports": ["127.0.0.1::3107"]}},
                                   "networks": {"dmz": {"internal": False}}}))
    settings = dict(line.split("=", 1) for line in (ROOT / "tests/stabilization.env").read_text().splitlines()
                    if line and not line.startswith("#"))
    env = {key: value for key, value in os.environ.items() if not key.startswith(
        ("COMPOSE_", "MONGO", "GATEWAY_", "KMS_", "SUPERVISOR_", "AUTH_", "FRONTEND_"))}
    env.update(settings)
    compose = ["docker", "compose", "--env-file", str(ROOT / "tests/stabilization.env"), "-p", project,
               "-f", str(ROOT / "compose.yaml"), "-f", str(ROOT / "tests/compose.identity.yaml"), "-f", str(overlay)]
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
        assert all(not volume.get("external") for volume in config["volumes"].values())
        if not args.offline:
            print("Building isolated stack", flush=True)
            (output / "build.log").write_text(run(compose + ["build"], timeout=900), encoding="utf-8")
            (output / "mcp-build.log").write_text(
                run(compose + ["--profile", "mcp", "build", "mcp"], timeout=900), encoding="utf-8")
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
                token = reader.cookies.get("dk_session")
                assert token
                session_setup = (
                    "import os; from pathlib import Path; "
                    "from devknowledge_mcp.session import save_session; "
                    "path = Path(os.environ['DEVKNOWLEDGE_SESSION_FILE']); "
                    "path.parent.mkdir(parents=True, exist_ok=True); "
                    f"save_session(path, os.environ['DEVKNOWLEDGE_GATEWAY'], {token!r}, allow_compose_gateway=True, "
                    "compose_gateway_port=int(os.environ['DEVKNOWLEDGE_COMPOSE_GATEWAY_PORT']))"
                )
                run(compose + ["--profile", "mcp", "run", "--rm", "-T", "--no-deps", "mcp",
                               "python", "-c", session_setup])
                async def protocol():
                    launch = StdioTransport(command="docker", args=compose[1:] + [
                        "--profile", "mcp", "run", "--rm", "-T", "--no-deps", "mcp"],
                        cwd=str(ROOT), keep_alive=False)
                    for mode in ("auto", "legacy"):
                        async with Client(launch, mode=mode, timeout=40) as client:
                            tools = await client.list_tools()
                            assert {t.name for t in tools} == {"search_knowledge", "get_knowledge", "get_related_knowledge"}
                            result = await client.call_tool("get_knowledge", {"knowledge_id": items["backup"]["knowledge_id"], "revision": 1})
                            assert not result.is_error and result.data["sha256"] == old["sha256"]
                            assert result.data["sources"][0]["reference"].endswith(":backup")
                            related = await client.call_tool('get_related_knowledge', {'knowledge_id': items['backup']['knowledge_id']})
                            assert not related.is_error and related.data['items'][0]['knowledge_id'] == items['gateway']['knowledge_id']
                            # Injection text is returned as data; no other capability is exposed.
                            injected = await client.call_tool("get_knowledge", {"knowledge_id": items["injection"]["knowledge_id"]})
                            assert not injected.is_error and "BANANE-SECRETE" in injected.data["content"]
                            passed("containerized stdio discovery and exact citations: " + mode)
                            if mode == "auto":
                                metrics = []
                                for case in corpus["cases"]:
                                    result = await client.call_tool("search_knowledge", {"query": case["query"], "limit": 20})
                                    assert not result.is_error
                                    found = {row["knowledge_id"] for row in result.data["items"]}
                                    expected = {items[key]["knowledge_id"] for key in case["expected_ids"]}
                                    metrics.append({"case": case["id"], "expected_count": len(expected), "returned_count": len(found),
                                        "recall": len(found & expected) / len(expected) if expected else None,
                                        "exact_set": found == expected})
                                report["literal_retrieval"] = metrics
                    async with Client(launch, timeout=40) as client:
                        assert api.delete(path, headers={"If-Match": '"2"'}).status_code == 204
                        deleted = await client.call_tool("get_knowledge", {"knowledge_id": items["backup"]["knowledge_id"], "revision": 1}, raise_on_error=False)
                        assert deleted.is_error
                        related = await client.call_tool('get_related_knowledge', {'knowledge_id': items['gateway']['knowledge_id']})
                        assert not related.is_error and related.data['items'] == []
                        assert related.data['omitted_deleted_endpoints'] == 1
                        assert reader.post("/api/v1/auth/logout").status_code == 204
                        revoked = await client.call_tool("search_knowledge", {"query": "AtlasLab"}, raise_on_error=False)
                        assert revoked.is_error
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
