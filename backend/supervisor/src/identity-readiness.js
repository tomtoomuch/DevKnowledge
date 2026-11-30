"use strict";

const { constantTimeKeyMatch } = require("./supervisor-authorization");

// Include legacy RBAC reads and administration dependencies. A null result is
// valid (fresh database); the operation must actually be authorized by MongoDB.
const IDENTITY_COLLECTIONS = Object.freeze([
  "sessions", "users", "user_roles", "roles", "role_permissions", "permissions",
  "auth_bootstrap", "identity_admin_mutex",
]);
const PATH = "/internal/v1/health/ready";

function createIdentityReadinessHandler({ mode, db, gatewayKey, peerGuard }) {
  // Coalesce overlapping health probes rather than growing the MongoDB queue.
  let pending;
  function check() {
    if (!pending) {
      pending = Promise.allSettled(IDENTITY_COLLECTIONS.map(async name => {
        // Only request an _id, never a password, token or account body.
        // MongoDB driver CSOT bounds selection, pool checkout and command time.
        await db.collection(name).findOne({}, { projection: { _id: 1 }, timeoutMS: 2500 });
      })).then(results => results.every(result => result.status === "fulfilled"))
        .finally(() => { pending = undefined; });
    }
    return pending;
  }
  return async (req, res) => {
    res.setHeader("content-type", "application/json; charset=utf-8");
    res.setHeader("cache-control", "no-store");
    res.setHeader("x-content-type-options", "nosniff");
    const send = (status, payload) => res.writeHead(status).end(JSON.stringify(payload));
    const unavailable = () => send(503, { status: "error", service: "supervisor" });
    try {
      if (req.method !== "GET" || req.url !== PATH || !(await peerGuard(req))) {
        return send(404, { detail: "Not found" });
      }
      if (!constantTimeKeyMatch(req.headers["x-service-key"], gatewayKey)) {
        return send(401, { detail: "Invalid service credential" });
      }
      if (mode !== "active" || !(await check())) return unavailable();
      return send(200, { status: "ok", service: "supervisor", mode: "active", dependency: "mongodb" });
    } catch {
      return unavailable();
    }
  };
}

module.exports = { createIdentityReadinessHandler };
