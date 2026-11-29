"""P4.0: isolated latency characterization; never touch a real project.
Requires a dedicated Linux Docker runner with sudo, nsenter and tc.
Incomplete evidence is NON_VERIFIED, not PASS.
"""
import argparse
import contextlib
import ipaddress
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import time
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
SERVICES = {"api-gateway", "api-kms", "supervisor", "mongodb", "frontend"}
PREFIX = "devknowledge-readiness-latency-test-"
PORTS = {("api-gateway", "supervisor"): 9109, ("api-gateway", "api-kms"): 8000,
         ("supervisor", "mongodb"): 27017, ("api-kms", "mongodb"): 27017}


class Unverified(RuntimeError):
    pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--profile", type=int, choices=(1500,2300,2500,2700,3000,4000))
    parser.add_argument("--group", choices=("all", "http", "mongo", "dns", "health", "lat-a01"), default="all")
    args = parser.parse_args()
    project = PREFIX + uuid4().hex[:12]
    directory = ROOT / "test-results" / project
    directory.mkdir(parents=True)
    env = {k: v for k, v in os.environ.items() if not k.startswith(
        ("COMPOSE_", "DOCKER_", "MONGODB_", "MONGO_INITDB_", "GATEWAY_", "KMS_",
         "SUPERVISOR_", "AUTH_", "FRONTEND_", "RESTORED_"))}
    settings = dict(line.split("=", 1) for line in (ROOT / "tests/stabilization.env").read_text().splitlines()
                    if line and not line.startswith("#"))
    env.update(settings)
    # Force the local daemon; do not inherit an external Docker context.
    env["DOCKER_HOST"] = "unix:///var/run/docker.sock"
    compose = ["docker", "compose", "--env-file", str(ROOT / "tests/stabilization.env"),
               "-p", project, "-f", str(ROOT / "compose.yaml"),
               "-f", str(ROOT / "tests/compose.identity.yaml"),
               "-f", str(ROOT / "tests/compose.readiness-latency.yaml")]
    report = {"project": project, "offline": args.offline, "group": args.group, "profile": args.profile, "checks": [], "success": False}
    started = False
    cookie = None

    def run(cmd, *, stdin=None, timeout=60, extra=None, check=True):
        result = subprocess.run(cmd, cwd=ROOT, env={**env, **(extra or {})},
                                input=stdin, text=True, capture_output=True, timeout=timeout)
        if check and result.returncode:
            # Never include command arguments or raw stdout: fixture cookie may be present.
            raise RuntimeError(f"{cmd[0]} returned {result.returncode}")
        return result

    def output(cmd, **kwargs):
        return run(cmd, **kwargs).stdout.strip()

    def persist():
        tmp = directory / "summary.tmp"
        tmp.write_text(json.dumps(report, indent=2), encoding="utf-8")
        tmp.replace(directory / "summary.json")

    def record(id_, verdict, **values):
        entry = {"id": id_, "verdict": verdict, **values}
        report["checks"].append(entry)
        persist()
        print(json.dumps(entry), flush=True)

    def verify(condition, message):
        if not condition:
            raise RuntimeError(message)

    def preflight():
        if os.name != "posix" or not all(shutil.which(x) for x in ("sudo", "nsenter", "ip", "tc", "unshare")):
            raise Unverified("Linux host tools missing")
        run(["sudo", "-n", "true"])
        report["kernel"] = output(["uname", "-r"])
        report["docker"] = output(["docker", "version", "--format", "{{.Server.Version}}"])
        report["compose"] = output(["docker", "compose", "version", "--short"])
        # Private ephemeral namespace; loopback never refers to runner networking.
        cmd = ["sudo", "-n", "unshare", "--net", "--", "sh", "-ec",
               "ip link set lo up; tc qdisc add dev lo root netem delay 10ms; "
               "tc -j qdisc show dev lo; tc qdisc del dev lo root"]
        result = run(cmd, check=False)
        if result.returncode or "netem" not in result.stdout:
            raise Unverified("netem preflight failed")
        record("PREFLIGHT", "PASS", netem=True)

    def inspect(service):
        verify(service in SERVICES, "unknown service")
        cid = output(compose + ["ps", "-q", service])
        verify(bool(re.fullmatch(r"[a-f0-9]{64}", cid)), "ambiguous container")
        obj = json.loads(output(["docker", "inspect", cid]))[0]
        labels = obj["Config"]["Labels"]
        verify(labels["com.docker.compose.project"] == project and
               labels["com.docker.compose.service"] == service, "container ownership mismatch")
        verify(obj["State"]["Running"] and obj["State"]["Pid"] > 1, "container not running")
        verify(not obj["HostConfig"].get("PortBindings"), "host port found")
        for mount in obj["Mounts"]:
            if mount["Type"] == "volume":
                verify(mount["Name"].startswith(project + "_"), "foreign volume")
            else:
                verify(mount["Type"] == "bind" and not mount["RW"] and
                       Path(mount["Source"]).resolve().is_relative_to(ROOT / "backend/mongodb"),
                       "unexpected mount")
        for name in obj["NetworkSettings"]["Networks"]:
            net = json.loads(output(["docker", "network", "inspect", name]))[0]
            verify(net["Internal"] and net["Labels"]["com.docker.compose.project"] == project,
                   "foreign or external network")
        return obj

    def ns(service, expected=None):
        obj = inspect(service)
        pid = obj["State"]["Pid"]
        # Revalidate identity and namespace inode before each command.
        inode = int(output(["sudo", "-n", "stat", "-Lc", "%i", f"/proc/{pid}/ns/net"]))
        verify(inode != os.stat("/proc/self/ns/net").st_ino, "host namespace")
        identity = (obj["Id"], pid, inode)
        if expected is not None:
            verify(identity == expected, "target changed")
        return identity, ["sudo", "-n", "nsenter", "--target", str(pid), "--net", "--"]

    @contextlib.contextmanager
    def delay(source, target, ms, *, dns=False):
        ident, cmd = ns(source)
        if dns:
            # Docker embedded resolver is normally on loopback; verify actual config.
            resolver = output(compose + ["exec", "-T", source, "cat", "/etc/resolv.conf"])
            addresses = re.findall(r"^nameserver\s+(\S+)", resolver, re.M)
            if addresses != ["127.0.0.11"]:
                raise Unverified("unexpected DNS resolver")
            dev, dest, port = "lo", "127.0.0.11", 53
            # Docker may DNAT the resolver to a high port before qdisc.
            # Match destination IP (all traffic to this resolver only).
        else:
            target_obj = inspect(target)
            dest = target_obj["NetworkSettings"]["Networks"][project + "_internal"]["IPAddress"]
            ipaddress.IPv4Address(dest)
            routes = json.loads(output(cmd + ["ip", "-j", "route", "get", dest]))
            verify(len(routes) == 1, "ambiguous route")
            dev, port = routes[0]["dev"], PORTS[(source, target)]
        verify(bool(re.fullmatch(r"[a-zA-Z0-9_.-]+", dev)), "invalid interface")
        before = json.loads(output(cmd + ["tc", "-j", "qdisc", "show", "dev", dev]))
        if any(q["kind"] not in ("noqueue",) for q in before):
            raise Unverified("existing qdisc cannot safely be replaced")
        installed = False
        try:
            ns(source, ident)
            run(cmd + ["tc", "qdisc", "add", "dev", dev, "root", "handle", "1:",
                       "prio", "bands", "3", "priomap", *(["0"] * 16)])
            installed = True
            run(cmd + ["tc", "qdisc", "add", "dev", dev, "parent", "1:3",
                       "handle", "30:", "netem", "delay", f"{ms}ms", "limit", "1000"])
            match = ["match", "ip", "dst", dest + "/32"]
            if not dns:
                match += ["match", "ip", "protocol", "6", "0xff",
                          "match", "ip", "dport", str(port), "0xffff"]
            run(cmd + ["tc", "filter", "add", "dev", dev, "protocol", "ip",
                       "parent", "1:", "prio", "10", "u32", *match, "flowid", "1:3"])

            def counters():
                ns(source, ident)
                rows = json.loads(output(cmd + ["tc", "-s", "-j", "qdisc", "show", "dev", dev]))
                row = next(q for q in rows if q.get("handle") == "30:")
                return int(row.get("packets", row.get("stats", {}).get("packets", 0)))

            initial = counters()
            record("INJECTION_START", "PASS", source=source, target=target, dns=dns, delay_ms=ms, interface=dev, qdisc=before)
            yield lambda: counters() - initial
        finally:
            if installed:
                ns(source, ident)
                run(cmd + ["tc", "qdisc", "del", "dev", dev, "root", "handle", "1:"])
                after = json.loads(output(cmd + ["tc", "-j", "qdisc", "show", "dev", dev]))
                clean = all(q["kind"] == "noqueue" for q in after)
                record("INJECTION_CLEANUP", "PASS" if clean else "FAIL", source=source, target=target, qdisc=after)
                verify(clean, "qdisc cleanup failed")

    client = (ROOT / "tests/readiness_latency.js").read_text()

    def measure(phase="measure", n=1):
        extra = {"LATENCY_PHASE": phase, "LATENCY_CONCURRENCY": str(n)}
        if phase == "outage":
            extra["LATENCY_COOKIE"] = cookie
        cmd = compose + ["exec", "-T", "-e", "LATENCY_PHASE", "-e", "LATENCY_CONCURRENCY"]
        if phase == "outage":
            cmd += ["-e", "LATENCY_COOKIE"]
        return json.loads(output(cmd + ["api-gateway", "node", "-"], stdin=client,
                                 extra=extra, timeout=40))

    def observe_mongo(label):
        # Only aggregate counts from the isolated MongoDB; never export documents/commands.
        code = """const a=db.getSiblingDB(\"admin\");
const r=a.auth(process.env.MONGO_INITDB_ROOT_USERNAME,process.env.MONGO_INITDB_ROOT_PASSWORD);
if(!r) quit(2);
const ops=a.aggregate([{$currentOp:{allUsers:true,idleConnections:false}},{$match:{active:true}},{$group:{_id:\"$op\",count:{$sum:1}}}]).toArray();
const stats=a.runCommand({serverStatus:1});
print(JSON.stringify({active:ops,connections:stats.connections,opcounters:stats.opcounters}));"""
        try:
            raw=output(compose+["exec","-T","mongodb","mongosh","--quiet","--nodb","--eval","const db=connect(\"mongodb://127.0.0.1:27017/admin\");"+code],timeout=8)
            record("MONGO_SAMPLE","OBSERVED",scenario=label,observation=json.loads(raw.splitlines()[-1]))
        except Exception as exc:
            record("MONGO_SAMPLE","NON_VERIFIED",scenario=label,reason=type(exc).__name__)

    def diagnostics(label):
        # Read-only transport observations; no credentials or raw command bodies.
        values = {}
        for service in ("supervisor", "api-kms"):
            try:
                _, cmd = ns(service)
                raw = output(cmd + ["ss", "-Htin", "dst", ":27017"], timeout=5)
                values[service] = {"tcp": raw[:16000]}
            except Exception as exc:
                values[service] = {"unavailable": type(exc).__name__}
        record("TRANSPORT", "OBSERVED", scenario=label, observations=values)

    def recover(start=None, label="recovery"):
        start = time.monotonic() if start is None else start
        # The acceptance deadline is unchanged. Continue observation only.
        elapsed = time.monotonic() - start
        while elapsed < 60:
            result = measure("diagnostic")
            elapsed = time.monotonic() - start
            status = result["results"][0]["status"]
            record("RECOVERY_SAMPLE", "OBSERVED", scenario=label,
                   elapsed_ms=elapsed * 1000, observation=result)
            if status != 200 and args.group == "lat-a01":
                diagnostics(label)
            if status == 200:
                accepted = elapsed <= 10
                record("RECOVERY", "PASS" if accepted else "FAIL",
                       scenario=label, recovery_ms=elapsed * 1000,
                       acceptance_ms=10000, observation_limit_ms=60000)
                return elapsed * 1000, accepted, True
            if elapsed >= 60:
                break
            time.sleep(.2)
        record("RECOVERY", "FAIL", scenario=label, recovery_ms=None,
               observed_until_ms=elapsed * 1000, acceptance_ms=10000,
               observation_limit_ms=60000)
        return None, False, False

    def health(target, budget, start=None):
        start = time.monotonic() if start is None else start
        while True:
            state = inspect("api-gateway")["State"]["Health"]
            elapsed = time.monotonic() - start
            if state["Status"] == target or elapsed >= budget:
                return elapsed * 1000, state["Status"] == target and elapsed <= budget
            time.sleep(.25)

    def traffic(id_, source, target, ms, repeats, expected):
        label = f"{id_}/{ms}"
        good = True
        with delay(source, target, ms) as packets:
            for i in range(repeats):
                before = packets()
                row = measure()
                count = packets() - before
                r = row["results"][0]
                ok = (row["live"]["status"] == 200 and r["status"] in expected
                      and r["ms"] <= 4500 and count > 0)
                record("TRAFFIC_SAMPLE", "PASS" if ok else "FAIL", scenario=label,
                       sample=i, injected_delay_ms=ms, packets=count, observation=row)
                good = good and ok
                if args.group == "lat-a01" and i in (0, repeats - 1):
                    diagnostics(label)
                    observe_mongo(label)
        t0 = time.monotonic()
        recovery, accepted, restored = recover(t0, label)
        record(id_, "PASS" if good and accepted else "FAIL", source=source,
               target=target, injected_delay_ms=ms, recovery_ms=recovery, restored=restored)
        return restored

    def scenario(id_, action):
        try:
            action()
        except Unverified as exc:
            record(id_, "NON_VERIFIED", reason=str(exc))
        except Exception as exc:
            record(id_, "FAIL", reason=type(exc).__name__ + ": " + str(exc))
        # Never continue on a potentially contaminated project.
        _, _, restored = recover(label=id_ + "/post")
        if not restored:
            raise RuntimeError("scenario did not restore baseline; remaining group blocked")


    try:
        preflight()
        config = json.loads(output(compose + ["config", "--format", "json"]))
        verify(set(config["services"]) == SERVICES, "unexpected services")
        verify(all(not s.get("ports") and not s.get("privileged") and not s.get("cap_add")
                   for s in config["services"].values()), "unsafe service configuration")
        verify(all(n.get("internal") and not n.get("external") and n["name"].startswith(project + "_")
                   for n in config["networks"].values()), "unsafe network")
        verify(all(not v.get("external") and v["name"].startswith(project + "_")
                   for v in config["volumes"].values()), "unsafe volume")
        verify(config["services"]["supervisor"]["read_only"] and
               "ALL" in config["services"]["supervisor"]["cap_drop"], "guard weakened")
        verify(config["services"]["supervisor"]["environment"]["SUPERVISOR_NETWORK_GUARD"] == "required"
               and config["services"]["api-kms"]["environment"]["KMS_NETWORK_GUARD"] == "required",
               "network guard disabled")
        verify(config["services"]["api-gateway"]["healthcheck"]["interval"] in ("15s", "15000ms", "15000000000ns"),
               "non-nominal health interval")
        if not args.offline:
            run(compose + ["pull", "mongodb"], timeout=300)
            run(compose + ["build"], timeout=900)
        for service in config["services"].values():
            run(["docker", "image", "inspect", service["image"]])
        started = True
        run(compose + ["up", "-d", "--no-build", "--pull", "never", "--wait"], timeout=180)
        report["images"] = {s: inspect(s)["Image"] for s in SERVICES}
        run(compose + ["exec", "-T", "supervisor", "node", "src/bootstrap-admin.js"],
            stdin=json.dumps({"username":"admin","password":"identity-test-password-only"}))
        cookie = measure("login")["cookie"]
        for n in [1,5,10,25]:
            row = measure(n=n)
            verify(all(x["status"] == 200 for x in row["results"]), "nominal concurrent probe failed")
            record("N3-concurrency", "PASS", n=n, observations=row["results"],
                   mongo_operation_count=None, residual_operations=None)
        for id_, source, target in ([] if args.group not in ("all", "http") else [("RLT-05.1","api-gateway","supervisor"),
                                     ("RLT-05.2","api-gateway","api-kms")]):
            for ms, n, expected in [(100,5,{200}),(500,5,{200}),(3500,10,{200,503}),
                                    (3900,10,{200,503}),(4100,10,{503}),(6000,5,{503})]:
                scenario(id_, lambda: traffic(id_,source,target,ms,n,expected))
        for id_,source in ([] if args.group not in ("all", "mongo", "lat-a01") else
                            ([("RLT-05.3","supervisor")] if args.group == "lat-a01" else
                             [("RLT-05.3","supervisor"),("RLT-05.4","api-kms")])):
            profiles = [(500,5),(1500,5),(2300,10),(2700,10),(4000,5)]
            if args.group == "lat-a01":
                profiles = [(1500,5),(2300,10),(2500,10),(2700,10),(3000,10),(4000,5)]
                if args.profile is not None:
                    profiles = [p for p in profiles if p[0] == args.profile]
            for ms,n in profiles:
                # The injected one-way delay is not equivalent to MongoDB operation time.
                scenario(id_, lambda: traffic(id_,source,"mongodb",ms,n,{200,503} if ms<4000 else {503}))
        for i in range(3 if args.group in ("all", "health") else 0):
            _, healthy = health("healthy",45)
            verify(healthy, "initial health not healthy")
            with delay("api-gateway","supervisor",6000) as packets:
                unhealthy, failed = health("unhealthy",65)
                record("HEALTH_SAMPLE", "PASS" if failed else "FAIL", cycle=i, transition_ms=unhealthy)
                verify(failed, "Docker unhealthy deadline exceeded")
                verify(packets()>0,"healthcheck traffic not observed")
                record("RLT-07.1","PASS",cycle=i,transition_ms=unhealthy)
            t0=time.monotonic()
            ready_ms, ready_ok, restored=recover(t0, "RLT-07.2")
            healthy_ms, healthy_ok=health("healthy",45,t0)
            record("RLT-07.2","PASS" if ready_ok and healthy_ok else "FAIL",cycle=i,readiness_ms=ready_ms,health_ms=healthy_ms)
            verify(restored, "health scenario did not restore readiness")
        # DNS must be proven by both filter counters AND measured resolver delay.
        try:
            if args.group not in ("all", "dns"):
                raise StopIteration
            with delay("supervisor",None,1500,dns=True) as packets:
                result=run(compose+["exec","-T","supervisor","node","-e",
                    "const t=performance.now();require('node:dns').lookup('api-gateway',{family:4},e=>{console.log(performance.now()-t);if(e)process.exitCode=1})"],timeout=15,check=False)
                elapsed=float(result.stdout.strip()) if not result.returncode else 0
                if packets()<=0 or elapsed<1000 or result.returncode:
                    raise Unverified("actual resolver delay not demonstrated")
                row=measure()
                verify(row["results"][0]["status"] in (200,503),"unexpected DNS readiness")
                # A non-Gateway peer must be rejected even with the correct fixture key.
                run(compose+["exec","-T","-e","SUPERVISOR_GATEWAY_KEY","api-kms","python","-c",
                    "import os,urllib.request,urllib.error\ntry:\n urllib.request.urlopen(urllib.request.Request('http://supervisor:9109/internal/v1/health/ready',headers={'x-service-key':os.environ['SUPERVISOR_GATEWAY_KEY']}),timeout=8)\nexcept urllib.error.HTTPError as e:\n assert e.code==404\nelse:\n raise RuntimeError('unexpected authorization')"],timeout=15)
                record("RLT-06.1","PASS",resolver_elapsed_ms=elapsed,packets=packets(),observations=row)
            recover()
            with delay("api-kms",None,1500,dns=True) as packets:
                dns_result=run(compose+["exec","-T","api-kms","python","-c","import socket,time;t=time.monotonic();socket.getaddrinfo('api-gateway',None,socket.AF_INET);print((time.monotonic()-t)*1000)"],timeout=15,check=False)
                dns_ms=float(dns_result.stdout.strip()) if not dns_result.returncode else 0
                if dns_ms<1000 or packets()<=0:
                    raise Unverified("KMS DNS delay not demonstrated")
                run(compose+["stop","supervisor"],timeout=90)
                try:
                    rows=measure("outage")
                    verify([x["status"] for x in rows]==[200,503,503,503],"fallback or incorrect outage response")
                    if packets()<=0:
                        raise Unverified("combined DNS degradation not observed")
                    record("RLT-06.2","PASS",observations=rows,packets=packets(),resolver_elapsed_ms=dns_ms)
                finally:
                    run(compose+["start","supervisor"],timeout=90)
            recover()
        except StopIteration:
            pass
        except Unverified as exc:
            record("RLT-06.1/2","NON_VERIFIED",reason=str(exc))
        # No claim of exact MongoDB operation counts or cancellation without instrumentation.
        record("N3-residual","NON_VERIFIED",reason="aggregate MongoDB/TCP samples cannot establish exact per-request operation counts, cancellation or DNS concurrency; full RBAC and integrity comparison remain outstanding")
        if args.offline:
            record("RLT-07.3", "FAIL" if any(x["verdict"]=="FAIL" for x in report["checks"]) else "NON_VERIFIED" if any(x["verdict"]=="NON_VERIFIED" for x in report["checks"]) else "PASS", group=args.group, offline=True)
        report["success"]=all(x["verdict"] in ("PASS", "OBSERVED") for x in report["checks"])
    except Unverified as exc:
        record("PREFLIGHT_OR_INJECTION","NON_VERIFIED",reason=str(exc))
    except Exception as exc:
        record("EXECUTION","FAIL",reason=str(exc))
    finally:
        try:
            if started:
                result=run(compose+["down","--volumes","--remove-orphans"],timeout=180,check=False)
                remaining=output(["docker","ps","-aq","--filter","label=com.docker.compose.project="+project])
                volumes=output(["docker","volume","ls","-q","--filter","label=com.docker.compose.project="+project])
                networks=output(["docker","network","ls","-q","--filter","label=com.docker.compose.project="+project])
                clean=result.returncode==0 and not (remaining or volumes or networks)
                record("CLEANUP","PASS" if clean else "FAIL")
                report["success"]=report["success"] and clean
        except Exception as exc:
            record("CLEANUP", "FAIL", reason=type(exc).__name__)
            report["success"] = False
        finally:
            persist()
    print("Report:", directory/"summary.json")
    return 0 if report["success"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
