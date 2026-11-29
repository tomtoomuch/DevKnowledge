"use strict";

const { randomBytes } = require("node:crypto");

function originUrl(value, name) {
  let origin;
  try { origin = new URL(value); } catch { throw new Error(name + " must be an HTTP(S) origin"); }
  if (!["http:", "https:"].includes(origin.protocol) || origin.username || origin.password ||
      origin.pathname !== "/" || origin.search || origin.hash) {
    throw new Error(name + " must be an HTTP(S) origin");
  }
  return origin;
}

async function probe(url, headers, expectedStatus, validPayload, timeoutMs) {
  try {
    const response = await fetch(url, {
      method: "GET",
      headers: { accept: "application/json", ...headers },
      redirect: "manual",
      signal: AbortSignal.timeout(timeoutMs),
    });
    if (response.status !== expectedStatus ||
        !/^application\/json(?:\s*;|$)/i.test(response.headers.get("content-type") || "")) {
      await response.body?.cancel();
      return false;
    }
    // Read a bounded body: an upstream service must not exhaust Gateway memory.
    let length = 0;
    const chunks = [];
    if (!response.body) return false;
    for await (const chunk of response.body) {
      length += chunk.length;
      if (length > 2048) return false;
      chunks.push(Buffer.from(chunk));
    }
    const payload = JSON.parse(Buffer.concat(chunks).toString("utf8"));
    return validPayload(payload);
  } catch {
    return false;
  }
}

/**
 * Nominal readiness is an AND of KMS/MongoDB and Supervisor identity/MongoDB.
 * The current Supervisor /health is process liveness only and accepts loopback
 * callers, not the Gateway. Instead, use its authenticated, read-only
 * /internal/v1/auth/me path with a fresh non-existent session. A precise 401
 * "Authentication required" proves that the active identity route reached
 * MongoDB; invalid service credentials, shadow mode and database failures
 * must not count as ready. No real session or secret is returned to the caller.
 *
 * A dedicated Supervisor identity readiness endpoint remains preferable.
 */
function createIdentityReadiness({ kmsBaseUrl, supervisorBaseUrl, supervisorKey, timeoutMs = 4000 }) {
  const kmsOrigin = originUrl(kmsBaseUrl, "KMS_BASE_URL");
  const supervisorOrigin = originUrl(supervisorBaseUrl, "SUPERVISOR_BASE_URL");
  if (typeof supervisorKey !== "string" || !/^[0-9a-f]{64}$/i.test(supervisorKey)) {
    throw new Error("SUPERVISOR_GATEWAY_KEY must be a 32-byte hex secret");
  }
  if (!Number.isInteger(timeoutMs) || timeoutMs < 1 || timeoutMs > 10000) {
    throw new Error("Invalid readiness timeout");
  }
  const kmsUrl = new URL("/health/ready", kmsOrigin);
  const identityUrl = new URL("/internal/v1/auth/me", supervisorOrigin);

  return async function ready(req, res) {
    res.setHeader("Cache-Control", "no-store");
    const nonexistentSession = "dk_session=" + randomBytes(32).toString("hex");
    const [kmsReady, supervisorReady] = await Promise.all([
      probe(kmsUrl, {}, 200, value =>
        value?.status === "ok" && value?.service === "api-kms" &&
        value?.dependency === "mongodb", timeoutMs),
      probe(identityUrl, {
        "x-service-key": supervisorKey,
        "x-session-cookie": nonexistentSession,
      }, 401, value => value?.detail === "Authentication required", timeoutMs),
    ]);
    if (!kmsReady || !supervisorReady) {
      return res.status(503).json({ status: "error", service: "api-gateway" });
    }
    return res.status(200).json({
      status: "ok", service: "api-gateway",
      dependencies: { kms: "ok", supervisor: "ok" },
    });
  };
}

module.exports = { createIdentityReadiness };
