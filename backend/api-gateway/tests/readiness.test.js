"use strict";

const http = require("node:http");
const request = require("supertest");
const { createApp } = require("../src/app");

const KEY = "a".repeat(64);
const SUPERVISOR_READY = { status: "ok", service: "supervisor", mode: "active", dependency: "mongodb" };
const KMS_READY = { status: "ok", service: "api-kms", dependency: "mongodb" };
let kmsServer, supervisorServer, kmsMode, supervisorMode, supervisorCalls, app;

function json(res, status, value) {
  res.writeHead(status, { "content-type": "application/json" });
  res.end(JSON.stringify(value));
}

function listen(server) {
  return new Promise(resolve => server.listen(0, "127.0.0.1", resolve));
}
async function stop(server) {
  if (!server?.listening) return;
  server.closeAllConnections();
  await new Promise(resolve => server.close(resolve));
}

beforeEach(async () => {
  kmsMode = "ready";
  supervisorMode = "ready";
  supervisorCalls = [];
  kmsServer = http.createServer((req, res) => {
    if (req.url !== "/health/ready") return json(res, 404, { detail: "Not found" });
    if (kmsMode === "down") return json(res, 503, { status: "error", dependency: "mongodb" });
    if (kmsMode === "invalid") return json(res, 200, { status: "ok", service: "unexpected" });
    if (kmsMode === "malformed") {
      res.writeHead(200, { "content-type": "application/json" }).end("not-json");
      return;
    }
    return json(res, 200, KMS_READY);
  });
  supervisorServer = http.createServer((req, res) => {
    supervisorCalls.push({ url: req.url, method: req.method, headers: req.headers });
    if (req.url !== "/internal/v1/health/ready") return json(res, 404, { detail: "Not found" });
    if (supervisorMode === "timeout") return;
    if (supervisorMode === "shadow") return json(res, 503, { status: "error", service: "supervisor" });
    if (supervisorMode === "disabled") return json(res, 404, { detail: "Not found" });
    if (supervisorMode === "wrong-mode") return json(res, 200, { ...SUPERVISOR_READY, mode: "shadow" });
    if (supervisorMode === "old-denial") return json(res, 401, { detail: "Authentication required" });
    if (supervisorMode === "down") return json(res, 503, { detail: "Identity unavailable" });
    if (supervisorMode === "bad-key") return json(res, 401, { detail: "Invalid service credential" });
    if (supervisorMode === "invalid") return json(res, 200, { status: "ok", service: "unexpected" });
    if (supervisorMode === "oversized") return json(res, 200, { ...SUPERVISOR_READY, detail: "A".repeat(4096) });
    return json(res, 200, SUPERVISOR_READY);
  });
  await Promise.all([listen(kmsServer), listen(supervisorServer)]);
  app = createApp({
    kmsBaseUrl: "http://127.0.0.1:" + kmsServer.address().port,
    supervisorBaseUrl: "http://127.0.0.1:" + supervisorServer.address().port,
    supervisorKey: KEY,
    identityAuthority: "supervisor",
    kmsTimeoutMs: 120,
  });
});

afterEach(async () => {
  await Promise.all([stop(supervisorServer), stop(kmsServer)]);
});

test("liveness stays independent of dependencies", async () => {
  kmsMode = "down"; supervisorMode = "down";
  await request(app).get("/health").expect(200, { status: "ok", service: "api-gateway" });
});

test("nominal readiness checks KMS and active identity/MongoDB without browser credentials", async () => {
  const response = await request(app).get("/health/ready")
    .set("Cookie", "dk_session=" + "f".repeat(64))
    .set("Authorization", "Bearer forged")
    .set("X-Service-Key", "forged")
    .expect(200);
  expect(response.body).toEqual({ status: "ok", service: "api-gateway",
    dependencies: { kms: "ok", supervisor: "ok" } });
  expect(response.headers["cache-control"]).toBe("no-store");
  expect(supervisorCalls).toHaveLength(1);
  const call = supervisorCalls[0];
  expect(call.method).toBe("GET");
  expect(call.headers["x-service-key"]).toBe(KEY);
  expect(call.url).toBe("/internal/v1/health/ready");
  expect(call.headers["x-session-cookie"]).toBeUndefined();
  expect(call.headers.cookie).toBeUndefined();
  expect(call.headers.authorization).toBeUndefined();
});

test.each([
  ["KMS/MongoDB unavailable", "down", "ready"],
  ["Supervisor identity/MongoDB unavailable", "ready", "down"],
  ["Supervisor shadow mode", "ready", "shadow"],
  ["Supervisor disabled mode", "ready", "disabled"],
  ["Supervisor wrong success mode", "ready", "wrong-mode"],
  ["Old negative introspection is not readiness", "ready", "old-denial"],
  ["Supervisor rejects service key", "ready", "bad-key"],
  ["KMS returns invalid success", "invalid", "ready"],
  ["KMS returns invalid JSON", "malformed", "ready"],
  ["Supervisor returns invalid success", "ready", "invalid"],
  ["Supervisor returns oversized body", "ready", "oversized"],
])("%s fails closed with a sanitized 503", async (_label, kms, supervisor) => {
  kmsMode = kms; supervisorMode = supervisor;
  const response = await request(app).get("/health/ready").expect(503);
  expect(response.body).toEqual({ status: "error", service: "api-gateway" });
  expect(JSON.stringify(response.body)).not.toContain(KEY);
});

test("Supervisor timeout is bounded and reported as 503", async () => {
  supervisorMode = "timeout";
  await request(app).get("/health/ready").expect(503, { status: "error", service: "api-gateway" });
});

test("Supervisor outage and recovery change readiness without a restart", async () => {
  const port = supervisorServer.address().port;
  await stop(supervisorServer);
  await request(app).get("/health/ready").expect(503);
  await new Promise(resolve => supervisorServer.listen(port, "127.0.0.1", resolve));
  await request(app).get("/health/ready").expect(200);
  kmsMode = "down";
  await request(app).get("/health/ready").expect(503);
  kmsMode = "ready";
  await request(app).get("/health/ready").expect(200);
});

test("legacy rollback keeps the historical KMS-only readiness response", async () => {
  supervisorMode = "down";
  const legacyApp = createApp({ identityAuthority: "legacy", authEnabled: false,
    kmsBaseUrl: "http://127.0.0.1:" + kmsServer.address().port, kmsTimeoutMs: 120 });
  await request(legacyApp).get("/health/ready").expect(200, KMS_READY);
  expect(supervisorCalls).toHaveLength(0);
});
