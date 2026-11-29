"use strict";
const assert = require("node:assert/strict");
const base = "http://127.0.0.1:" + process.env.GATEWAY_PORT;
const unaffected = "dk_session=" + "c".repeat(64);
const affected = "dk_session=" + "d".repeat(64);
const checks = [];
async function request(path, status, cookie, body) {
    const response = await fetch(base + path, {
        method: body ? "POST" : "GET",
        headers: {...(cookie ? {cookie} : {}), ...(body ? {"content-type":"application/json"} : {})},
        body: body ? JSON.stringify(body) : undefined,
        signal: AbortSignal.timeout(12000)
    });
    assert.equal(response.status, status, path + " unexpected HTTP status");
    return response.json();
}
async function ready() {
    assert.deepEqual(await request("/health/ready",200),
        {status:"ok",service:"api-gateway",dependencies:{kms:"ok",supervisor:"ok"}});
}
async function main() {
    switch (process.env.IDENTITY_TEST_PHASE) {
    case "nominal":
        await ready();
        assert.equal((await request("/api/v1/auth/me",200,unaffected)).username,"legacy-reader");
        checks.push("INT-01 consolidated nominal readiness and historical session");
        break;
    case "before-pending":
        await ready();
        assert.equal((await request("/api/v1/auth/me",200,affected)).username,"convergence-pending");
        await request("/api/v1/auth/me",200,unaffected);
        checks.push("D037 both synthetic sessions initially usable");
        break;
    case "pending-live":
        await ready();
        await request("/api/v1/auth/me",401,affected);
        await request("/api/v1/auth/login",401,null,{username:"convergence-pending",password:"identity-test-password-only"});
        await request("/api/v1/auth/me",200,unaffected);
        checks.push("INT-05 live pending account denied; independent session and readiness preserved");
        break;
    case "unavailable":
        await request("/health",200);
        assert.deepEqual(await request("/health/ready",503),{status:"error",service:"api-gateway"});
        await request("/api/v1/auth/me",503,unaffected);
        await request("/api/v1/knowledges",503,unaffected);
        checks.push("INT-10 failed Supervisor startup observed by running Gateway without fallback");
        break;
    case "pending-recovered":
        await ready();
        await request("/api/v1/auth/me",401,affected);
        assert.equal((await request("/api/v1/auth/me",200,unaffected)).username,"legacy-reader");
        const logged = await request("/api/v1/auth/login",200,null,{username:"convergence-pending",password:"identity-test-password-only"});
        assert.equal(logged.username,"convergence-pending");
        checks.push("INT-04/06 old affected session denied; new login and unrelated historical session work");
        break;
    default:
        throw Error("Unsupported convergence phase");
    }
}
main().then(()=>console.log(JSON.stringify({checks}))).catch(error=>{console.error(error.message);process.exitCode=1;});
