"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const { createServer } = require("../src/server");
const { createIdentityReadinessHandler } = require("../src/identity-readiness");
const { startIdentityAuthority } = require("../src/identity-runtime");
const KEY = "a".repeat(64);
const PATH = "/internal/v1/health/ready";
const names = ["sessions", "users", "user_roles", "roles", "role_permissions", "permissions", "auth_bootstrap", "identity_admin_mutex"];
const READY = { status: "ok", service: "supervisor", mode: "active", dependency: "mongodb" };
const DOWN = { status: "error", service: "supervisor" };

async function fixture(fn, mode = "active") {
  let failure = null, peer = true;
  const reads = [];
  const db = { collection: name => ({ findOne: async (filter, options) => {
    reads.push(name);
    assert.deepEqual(filter, {});
    assert.deepEqual(options, { projection: { _id: 1 }, timeoutMS: 2500 });
    if (failure === "*" || failure === name) throw new Error("PRIVATE_DRIVER_DETAILS");
    return null;
  } }) };
  const handler = mode === "disabled" ? (await startIdentityAuthority({ mode })).readinessHandler :
    createIdentityReadinessHandler({ mode, db, gatewayKey: KEY, peerGuard: async () => peer });
  const server = createServer(async () => ({}), async () => true, null, null, null, handler);
  await new Promise(resolve => server.listen(0, "127.0.0.1", resolve));
  const call = (path = PATH, key = KEY, method = "GET") => fetch(
    "http://127.0.0.1:" + server.address().port + path,
    { method, headers: { "x-service-key": key }, signal: AbortSignal.timeout(3000) });
  try { await fn({ call, reads, fail: name => { failure = name; }, deny: () => { peer = false; } }); }
  finally { server.closeAllConnections(); await new Promise(resolve => server.close(resolve)); }
}

test("active native readiness reads all collections and never needs a session", async () => fixture(async ({ call, reads }) => {
  const response = await call();
  assert.equal(response.status, 200);
  assert.deepEqual(await response.json(), READY);
  assert.equal(response.headers.get("cache-control"), "no-store");
  assert.deepEqual(reads.sort(), [...names].sort());
}));

test("all collection failures, general outage and recovery leave liveness independent", async () => fixture(async ({ call, fail }) => {
  for (const name of [...names, "*"]) {
    fail(name);
    const response = await call();
    assert.equal(response.status, 503);
    assert.deepEqual(await response.json(), DOWN);
    assert.equal((await call("/health")).status, 200);
  }
  fail(null);
  assert.equal((await call()).status, 200);
}));

test("readiness requires peer, key, GET and exact path before any database read", async () => fixture(async ({ call, reads, deny }) => {
  assert.equal((await call(PATH, "invalid")).status, 401);
  assert.equal((await call(PATH, KEY, "POST")).status, 404);
  assert.equal((await call(PATH + "?extra=1")).status, 404);
  deny();
  assert.equal((await call()).status, 404);
  assert.deepEqual(reads, []);
}));

test("shadow is not active and disabled mounts no endpoint", async () => {
  await fixture(async ({ call, reads }) => {
    assert.equal((await call()).status, 503);
    assert.equal((await call("/health")).status, 200);
    assert.deepEqual(reads, []);
  }, "shadow");
  await fixture(async ({ call, reads }) => {
    assert.equal((await call()).status, 404);
    assert.equal((await call("/health")).status, 200);
    assert.deepEqual(reads, []);
  }, "disabled");
});
