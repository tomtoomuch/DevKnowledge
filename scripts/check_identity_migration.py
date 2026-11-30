"""Qualify Supervisor identity on disposable volumes, with prepared-image offline replay.

Never reads .env or accepts a project name. Existing application data is not used.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import time
from uuid import uuid4

from mongodb_backup import AUTH, backup, restore

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    project = "devknowledge-identity-test-" + uuid4().hex[:12]
    settings = dict(line.split("=", 1) for line in (ROOT / "tests/stabilization.env").read_text().splitlines()
                    if line and not line.startswith("#"))
    env = {key: value for key, value in os.environ.items() if not key.startswith(
        ("COMPOSE_", "MONGODB_", "MONGO_INITDB_", "GATEWAY_", "KMS_", "SUPERVISOR_", "AUTH_", "FRONTEND_"))}
    env.update(settings)
    compose = ["docker", "compose", "--env-file", str(ROOT / "tests/stabilization.env"), "-p", project,
               "-f", str(ROOT / "compose.yaml"), "-f", str(ROOT / "tests/compose.identity.yaml")]
    directory = ROOT / "test-results" / project
    directory.mkdir(parents=True)
    report = {"project": project, "offline": args.offline, "checks": [], "success": False}
    restored_volume = None
    recovery = None

    def run(command, *, stdin=None, check=True, timeout=180):
        result = subprocess.run(command, cwd=ROOT, env=env, input=stdin, text=True,
                                encoding="utf-8", errors="replace", capture_output=True, timeout=timeout)
        if check and result.returncode:
            output = result.stdout + result.stderr
            for key, value in settings.items():
                if "PASSWORD" in key or "KEY" in key:
                    output = output.replace(value, "<test-secret>")
            raise RuntimeError(output[-6000:])
        return result

    def passed(label):
        report["checks"].append(label)
        print("PASS " + label, flush=True)

    def healthy(command):
        until = time.monotonic() + 120
        while time.monotonic() < until:
            rows = run(command + ["ps", "--format", "json"], check=False).stdout.strip()
            if rows:
                records = json.loads(rows) if rows.startswith("[") else [json.loads(line) for line in rows.splitlines()]
                if len(records) == 5 and all(row.get("Health") == "healthy" for row in records):
                    return
            time.sleep(2)
        raise RuntimeError("Identity stack did not become healthy")

    def probe(command, phase):
        script = (ROOT / "tests/identity_roundtrip.js").read_text(encoding="utf-8")
        result = run(command + ["exec", "-T", "-e", "IDENTITY_TEST_PHASE=" + phase, "api-gateway", "node", "-"], stdin=script)
        for label in json.loads(result.stdout)["checks"]:
            passed(phase + ": " + label)

    def supervisor_liveness():
        run(compose + ["exec", "-T", "supervisor", "node", "-e",
                       "fetch('http://127.0.0.1:9109/health',{signal:AbortSignal.timeout(2000)}).then(r=>{if(r.status!==200)process.exitCode=1}).catch(()=>process.exitCode=1)"])

    def identity_privilege(action):
        # Only the disposable project: revoke/restore one read action, preserving
        # all other permissions, connectivity and the independent KMS account.
        script = AUTH + """
const result = database.runCommand({ACTION: "supervisorIdentityOwner",
    privileges: [{resource: {db: database.getName(), collection: "sessions"}, actions: ["find"]}]});
if (result.ok !== 1) throw Error("Privilege change failed");
""".replace("ACTION", action)
        run(compose + ["exec", "-T", "mongodb", "mongosh", "--quiet", "--nodb", "--eval", script])

    def eventual_probe(phase):
        until = time.monotonic() + 45
        while True:
            try:
                probe(compose, phase)
                return
            except RuntimeError:
                if time.monotonic() >= until:
                    raise
                time.sleep(2)


    def mongo_test(script):
        return run(compose + ["exec", "-T", "mongodb", "mongosh", "--quiet", "--nodb", "--eval",
                              AUTH + script]).stdout.strip()

    def gateway_phase(phase):
        # A separate script avoids changing the previously qualified W2 assertions.
        script = (ROOT / "tests/identity_convergence.js").read_text(encoding="utf-8")
        result = run(compose + ["exec", "-T", "-e", "IDENTITY_TEST_PHASE=" + phase,
                                "api-gateway", "node", "-"], stdin=script)
        for label in json.loads(result.stdout)["checks"]:
            passed(label)

    def rejected_start():
        # Test overlay disables restart loops. Assert real process failure, not merely a failed healthcheck.
        run(compose + ["start", "supervisor"], check=False)
        container = run(compose + ["ps", "-a", "-q", "supervisor"]).stdout.strip()
        assert container and "\n" not in container
        until = time.monotonic() + 30
        while time.monotonic() < until:
            state = json.loads(run(["docker", "inspect", container]).stdout)[0]["State"]
            if state["Status"] == "exited" and state["ExitCode"] == 1:
                break
            time.sleep(1)
        else:
            raise RuntimeError("Supervisor did not refuse startup with exit code 1")
        logs = run(compose + ["logs", "--no-color", "supervisor"]).stdout
        assert "Supervisor startup failed" in logs
        gateway_phase("unavailable")

    def cold_start_rejected():
        # Keep the existing stopped container; exercise actual Compose dependency gating.
        run(compose + ["stop", "api-gateway", "api-kms", "supervisor"])
        result = run(compose + ["up", "-d", "--no-build", "--pull", "never", "api-gateway"],
                     check=False, timeout=120)
        assert result.returncode != 0, "Compose unexpectedly started Gateway with failed Supervisor"
        running = run(compose + ["ps", "--status", "running", "--services"]).stdout.split()
        assert "api-gateway" not in running and "supervisor" not in running
        run(compose + ["stop", "api-gateway", "api-kms", "supervisor"])
        passed("Compose cold start is blocked by failed Supervisor dependency")

    def recovered_start():
        run(compose + ["up", "-d", "--no-build", "--pull", "never"], timeout=180)
        healthy(compose)
        eventual_probe("readiness-recovery")

    def convergence_faults(config):
        # Recheck isolation before any direct database fault injection.
        assert project.startswith("devknowledge-identity-test-")
        assert all(not service.get("ports") for service in config["services"].values())
        assert all(network.get("internal") for network in config["networks"].values())
        assert all(not v.get("external") and v.get("name", "").startswith(project + "_")
                   for v in config["volumes"].values())
        assert all(s.get("restart") == "no" for s in config["services"].values())
        gateway_phase("nominal")
        # D036: emulate an interrupted provision of the canonical EDITOR role.
        # Save only a synthetic grant document in memory; no production grants are touched.
        run(compose + ["stop", "supervisor"])
        grant = json.loads(mongo_test("""
const role = database.roles.findOne({code:"EDITOR"});
const permission = database.permissions.findOne({code:"knowledge.update"});
if (!role || !permission || Object.hasOwn(role,"identity_seed_pending")) throw Error("Invalid D036 fixture");
const link = database.role_permissions.findOne({role_id:role._id,permission_id:permission._id});
if (!link) throw Error("Missing synthetic grant");
if (database.role_permissions.deleteOne({_id:link._id}).deletedCount !== 1) throw Error("Grant injection failed");
if (database.roles.updateOne({_id:role._id},{$set:{identity_seed_pending:true}}).matchedCount !== 1) throw Error("Marker injection failed");
print(EJSON.stringify(link,{relaxed:false}));
"""))
        rejected_start()
        mongo_test("""
const link = EJSON.deserialize(GRANT);
if (database.role_permissions.findOne({_id:link._id})) throw Error("Revoked grant recreated");
if (!database.roles.findOne({_id:link.role_id,identity_seed_pending:true})) throw Error("Marker lost");
""".replace("GRANT", json.dumps(grant)))
        passed("INT-02 D036 real process refused startup; Gateway 503; revoked grant not recreated")
        cold_start_rejected()
        # Explicit recovery decision: restore precisely the known synthetic grant after certified backup.
        backup(compose, directory / "d036-before-recovery", env=env)
        mongo_test("""
const link = EJSON.deserialize(GRANT);
if (!database.roles.findOne({_id:link.role_id,identity_seed_pending:true})) throw Error("Marker absent");
if (database.role_permissions.findOne({_id:link._id})) throw Error("Unexpected grant");
database.role_permissions.insertOne(link);
if (database.roles.updateOne({_id:link.role_id,identity_seed_pending:true},{$unset:{identity_seed_pending:""}}).matchedCount !== 1) throw Error("Recovery marker changed");
""".replace("GRANT", json.dumps(grant)))
        recovered_start()
        gateway_phase("nominal")
        passed("INT-04 D036 explicit synthetic operator recovery after backup returns readiness 200")

        # D037: legacy session remains the independent unaffected control.
        # Seed a second synthetic legacy identity with a known test-only cookie and valid hash.
        mongo_test("""
const crypto = require("crypto");
const user = "27ff2e80-bdab-49c7-8cb1-85a94325f690";
const fixtureAdmin = database.users.findOne({username_key:"admin"});
const role = database.roles.findOne({code:"READER"});
if (!fixtureAdmin || !role || !fixtureAdmin.password_hash) throw Error("Invalid D037 fixture");
database.users.insertOne({_id:user,username:"convergence-pending",username_key:"convergence-pending",account_status:"ACTIVE",password_hash:fixtureAdmin.password_hash,revision:1,deleted_at:null});
database.user_roles.insertOne({_id:user+":"+role._id,user_id:user,role_id:role._id,assigned_at:new Date("2020-01-01T00:00:00Z")});
database.sessions.insertOne({_id:crypto.createHash("sha256").update("d".repeat(64)).digest("hex"),user_id:user,identity_revision:1,created_at:new Date(),expires_at:new Date(Date.now()+28800000)});
""")
        gateway_phase("before-pending")
        # Synthetic durable mutation while the service is live, with no concurrent admin writes.
        mongo_test("""
const user = "27ff2e80-bdab-49c7-8cb1-85a94325f690";
if (database.users.updateOne({_id:user,revision:1},{$set:{revision:2,identity_pending:{revision:2,sync_roles:false}}}).matchedCount !== 1) throw Error("Mutation injection failed");
const lock = database.identity_admin_mutex.updateOne({_id:"admin",owner:{$exists:false}},{$set:{owner:"convergence-abandoned",acquired_at:new Date("2020-01-01T00:00:00Z")}}, {upsert:true});
if (lock.matchedCount + lock.upsertedCount !== 1) throw Error("Mutex injection failed");
""")
        gateway_phase("pending-live")
        run(compose + ["stop", "supervisor"])
        rejected_start()
        mongo_test("""
const user = "27ff2e80-bdab-49c7-8cb1-85a94325f690";
if (!database.users.findOne({_id:user,revision:2,"identity_pending.revision":2})) throw Error("Pending marker lost");
if (!database.identity_admin_mutex.findOne({_id:"admin",owner:"convergence-abandoned"})) throw Error("Mutex stolen");
if (database.sessions.countDocuments({user_id:user}) !== 1) throw Error("Unexpected session mutation");
""")
        passed("INT-03 D037 real process refused startup; mutex and pending state preserved")
        cold_start_rejected()
        backup(compose, directory / "d037-before-recovery", env=env)
        mongo_test("""
const result = database.identity_admin_mutex.updateOne({_id:"admin",owner:"convergence-abandoned"},{$unset:{owner:"",acquired_at:"",expires_at:""}});
if (result.matchedCount !== 1) throw Error("Operator lease mismatch");
""")
        recovered_start()
        mongo_test("""
const user = "27ff2e80-bdab-49c7-8cb1-85a94325f690";
if (!database.users.findOne({_id:user,revision:2,identity_pending:{$exists:false}})) throw Error("Pending not reconciled");
if (database.sessions.countDocuments({user_id:user}) !== 0) throw Error("Old session not purged");
const assignment = database.user_roles.findOne({user_id:user});
if (!assignment || assignment.assigned_at.toISOString() !== "2020-01-01T00:00:00.000Z") throw Error("History changed");
if (database.identity_admin_mutex.findOne({_id:"admin",owner:{$exists:true}})) throw Error("Mutex still held");
""")
        gateway_phase("pending-recovered")
        passed("INT-04/06/08 D037 operator recovery after backup; unrelated session and RBAC history preserved")

    try:
        config = json.loads(run(compose + ["config", "--format", "json"]).stdout)
        assert all(not service.get("ports") for service in config["services"].values())
        assert all(network.get("internal") for network in config["networks"].values())
        assert config["services"]["api-kms"]["environment"]["KMS_SERVICE_TOKEN_MODE"] == "required"
        assert config["services"]["supervisor"]["environment"]["SUPERVISOR_IDENTITY_MODE"] == "active"
        passed("normal identity configuration, no published ports, both networks internal")
        if not args.offline:
            print("Building isolated identity stack", flush=True)
            result = run(compose + ["build"], timeout=900)
            (directory / "build.log").write_text(result.stdout + result.stderr, encoding="utf-8")
        run(compose + ["up", "-d", "--no-build", "--pull", "never"], timeout=180)
        healthy(compose)
        passed("all five services healthy with separate restricted MongoDB accounts")
        for container in run(compose + ["ps", "-q"]).stdout.split():
            actual = json.loads(run(["docker", "inspect", container]).stdout)[0]
            assert not actual["HostConfig"].get("PortBindings")
            for name in actual["NetworkSettings"]["Networks"]:
                network = json.loads(run(["docker", "network", "inspect", name]).stdout)[0]
                assert network["Internal"] is True
        passed("running containers use only internal networks and publish no host ports")
        report["images"] = json.loads(run(compose + ["images", "--format", "json"]).stdout)
        run(compose + ["exec", "-T", "supervisor", "node", "src/bootstrap-admin.js"],
            stdin=json.dumps({"username": "admin", "password": "identity-test-password-only"}))
        second = run(compose + ["exec", "-T", "supervisor", "node", "src/bootstrap-admin.js"],
                     stdin=json.dumps({"username": "second-admin", "password": "identity-test-password-only"}), check=False)
        assert second.returncode != 0
        passed("Supervisor bootstrap succeeds once and refuses overwriting existing accounts")
        # Synthetic legacy KMS account and pre-existing opaque session. No revision
        # or role_codes projection: resolve its original RBAC collections.
        seed = AUTH + """
const crypto = require('crypto');
const user = '59d6ec27-3cd4-4ae5-b60b-9ca0c1326c6a';
const role = database.roles.findOne({code:'READER'})._id;
database.users.insertOne({_id:user, username:'legacy-reader', username_key:'legacy-reader',
    account_status:'ACTIVE', password_hash:'scrypt$32768$8$3$05050505050505050505050505050505$ca11c67192cc87ee6897c100b896b31e3549d6d6080120d66614bcfac0b9fe095cfd50ce4c33c81527256fd44d0387a9187f7f8454b63e044c39310b845da012'});
database.user_roles.insertOne({_id:user+':'+role,user_id:user,role_id:role,assigned_at:new Date()});
database.sessions.insertOne({_id:crypto.createHash('sha256').update('c'.repeat(64)).digest('hex'),
    user_id:user,created_at:new Date(),expires_at:new Date(Date.now()+28800000)});
"""
        run(compose + ["exec", "-T", "mongodb", "mongosh", "--quiet", "--nodb", "--eval", seed])
        probe(compose, "initial")
        # Check real MongoDB authorization from each service's own credentials.
        restricted = """
const {MongoClient}=require('mongodb');
(async()=>{const c=new MongoClient('mongodb://mongodb:27017/', {auth:{username:process.env.MONGODB_USERNAME,password:process.env.MONGODB_PASSWORD},authSource:process.env.MONGODB_AUTH_SOURCE});
try{await c.connect();let refused=false;try{await c.db(process.env.MONGODB_DATABASE).collection('knowledge_items').findOne();}catch(e){refused=e.code===13;}if(!refused)throw Error('overprivileged');}
finally{await c.close();}})().catch(()=>process.exitCode=1);
"""
        run(compose + ["exec", "-T", "supervisor", "node", "-"], stdin=restricted)
        restricted_python = """
import os
from pymongo import MongoClient
from pymongo.errors import OperationFailure
with MongoClient('mongodb://mongodb:27017', username=os.environ['MONGODB_USERNAME'], password=os.environ['MONGODB_PASSWORD'], authSource=os.environ['MONGODB_AUTH_SOURCE']) as c:
    try:
        c[os.environ['MONGODB_DATABASE']]['users'].find_one()
    except OperationFailure as e:
        assert e.code == 13
    else:
        raise AssertionError('KMS can read identity')
"""
        run(compose + ["exec", "-T", "api-kms", "python", "-"], stdin=restricted_python)
        passed("MongoDB denies business reads to Supervisor and identity reads to KMS")
        # No host ports or external volumes are permitted for fault injection.
        assert all(not volume.get("external") and volume.get("name", "").startswith(project + "_")
                   for volume in config["volumes"].values())
        convergence_faults(config)
        supervisor_liveness()
        identity_privilege("revokePrivilegesFromRole")
        try:
            eventual_probe("identity-denied")
            supervisor_liveness()
            passed("sessions find denied only: KMS ready, Supervisor live, identity and Gateway readiness 503")
        finally:
            identity_privilege("grantPrivilegesToRole")
        eventual_probe("readiness-recovery")
        passed("identity grant restored: readiness 200 without restarting services")
        run(compose + ["stop", "mongodb"])
        eventual_probe("mongo-outage")
        supervisor_liveness()
        passed("general MongoDB outage: both data paths unavailable, Supervisor and Gateway live")
        run(compose + ["start", "mongodb"])
        healthy(compose)
        eventual_probe("readiness-recovery")
        passed("MongoDB recovery without restarting Supervisor or Gateway")
        run(compose + ["stop", "supervisor"])
        run(compose + ["exec", "-T", "api-kms", "python", "-c",
                       "import urllib.request; r=urllib.request.urlopen('http://127.0.0.1:8000/health/ready', timeout=4); assert r.status == 200"])
        passed("KMS local readiness remains 200 with Supervisor stopped; network guard unchanged")
        probe(compose, "outage")
        run(compose + ["start", "supervisor"])
        healthy(compose)
        eventual_probe("readiness-recovery")
        run(compose + ["restart", "mongodb", "api-kms", "supervisor", "api-gateway"], timeout=180)
        healthy(compose)
        probe(compose, "recovery")
        passed("restart preserves historical accounts, sessions and knowledge access")
        run(compose + ["exec", "-T", "supervisor", "node", "src/metrics-backup.js",
                       "/var/lib/devknowledge-supervisor/identity-test-backup.sqlite3"])
        passed("SQLite online backup verifies integrity on the isolated metrics volume")
        backup(compose, directory / "backup", env=env)
        restored = restore(compose, directory / "backup", env=env, keep_volume=True)
        restored_volume = restored["volume"]
        assert restored["verified"]
        passed("MongoDB backup/restoration verifies documents, indexes and restricted service grants")
        healthy(compose)
        run(compose + ["stop"])
        overlay = directory / "restore.yaml"
        overlay.write_text("volumes:\n  mongodb:\n    external: true\n    name: " + restored_volume + "\n    driver: !reset null\n", encoding="utf-8")
        recovery = compose.copy()
        recovery[recovery.index("-p") + 1] = project + "-restored"
        recovery += ["-f", str(overlay)]
        run(recovery + ["up", "-d", "--no-build", "--pull", "never"], timeout=180)
        healthy(recovery)
        probe(recovery, "recovery")
        passed("restored application starts offline and accepts the historical session")
        report["success"] = True
    except Exception as exc:
        report["error"] = str(exc)
        raise
    finally:
        for command in [recovery, compose]:
            if command:
                result = run(command + ["logs", "--no-color"], check=False)
                suffix = "restored" if command is recovery else "source"
                (directory / (suffix + ".log")).write_text(result.stdout, encoding="utf-8")
                cleanup = run(command + ["down", "--volumes"], check=False)
                report[suffix + "_cleanup"] = cleanup.returncode == 0
        if restored_volume:
            report["restore_volume_cleanup"] = run(["docker", "volume", "rm", restored_volume], check=False).returncode == 0
        (directory / "summary.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        print("Report: " + str(directory / "summary.json"), flush=True)


if __name__ == "__main__":
    main()
