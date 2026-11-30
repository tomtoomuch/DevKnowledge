"use strict";

const { createHash, randomBytes, randomUUID, scrypt: rawScrypt } = require("node:crypto");
const { promisify } = require("node:util");
const { BUILTIN_ROLES } = require("./mongo-session-lookup");
const { usernameKey, hasValidPasswordHash } = require("./identity-sessions");
const scrypt = promisify(rawScrypt);
const now = () => new Date(Math.floor(Date.now() / 1000) * 1000);
const fail = (status, message) => { throw Object.assign(new Error(message), { status }); };
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

// Same UUIDv5 namespace and names as Python uuid5(NAMESPACE_URL, ...).
function uid(kind, code) {
  const hash = createHash("sha1").update(Buffer.from("6ba7b8119dad11d180b400c04fd430c8", "hex"))
    .update(`devknowledge:${kind}:${code}`).digest().subarray(0, 16);
  hash[6] = (hash[6] & 15) | 80;
  hash[8] = (hash[8] & 63) | 128;
  const value = hash.toString("hex");
  return `${value.slice(0,8)}-${value.slice(8,12)}-${value.slice(12,16)}-${value.slice(16,20)}-${value.slice(20)}`;
}

function validatePassword(password) {
  if (typeof password !== "string" || [...password].length < 12 || [...password].length > 256 || !password.trim()) {
    fail(422, "Password must have 12 to 256 characters");
  }
}
async function hashPassword(password) {
  validatePassword(password);
  const salt = randomBytes(16);
  const hash = await scrypt(password, salt, 64, { N: 32768, r: 8, p: 3, maxmem: 64 * 1024 * 1024 });
  return `scrypt$32768$8$3$${salt.toString("hex")}$${hash.toString("hex")}`;
}
function validateRoles(roles) {
  if (!Array.isArray(roles) || !roles.length || roles.length > 3 || new Set(roles).size !== roles.length ||
      roles.some(role => !Object.hasOwn(BUILTIN_ROLES, role))) fail(422, "Invalid roles");
  return [...roles].sort();
}
function fields(payload, allowed, required = []) {
  if (!payload || typeof payload !== "object" || Array.isArray(payload) ||
      Object.keys(payload).some(key => !allowed.includes(key)) ||
      required.some(key => !Object.hasOwn(payload, key))) fail(422, "Invalid account payload");
}
function revision(header) {
  if (header === undefined) fail(428, "If-Match is required; read the resource first");
  if (typeof header !== "string" || !/^"(0|[1-9][0-9]{0,15})"$/.test(header)) fail(400, "Invalid If-Match");
  const value = Number(header.slice(1, -1));
  if (!Number.isSafeInteger(value) || value >= Number.MAX_SAFE_INTEGER) fail(400, "Revision is out of range");
  return value;
}

async function initializeIdentity(db) {
  await db.collection("users").createIndex({ username_key: 1 }, { unique: true, name: "username_unique" });
  await db.collection("user_roles").createIndex({ user_id: 1, role_id: 1 }, { unique: true });
  await db.collection("role_permissions").createIndex({ role_id: 1, permission_id: 1 }, { unique: true });
  await db.collection("sessions").createIndex({ expires_at: 1 }, { expireAfterSeconds: 0, name: "expiry" });
  for (const [code, permissions] of Object.entries(BUILTIN_ROLES)) {
    const roleId = uid("role", code);
    const seeded = await db.collection("roles").updateOne({ _id: roleId }, { $setOnInsert: {
      code, name: code[0] + code.slice(1).toLowerCase(), description: "Built-in local role",
      identity_seed_pending: true,
    } }, { upsert: true });
    if (seeded.upsertedCount !== 1) {
      const existing = await db.collection("roles").findOne({ _id: roleId });
      if (!existing || Object.hasOwn(existing, "identity_seed_pending")) {
        throw new Error("Incomplete built-in role initialization; operator review required");
      }
    }
    for (const permission of permissions) {
      const permissionId = uid("permission", permission);
      const [resource, action] = permission.split(".");
      await db.collection("permissions").updateOne({ _id: permissionId }, { $setOnInsert: {
        code: permission, resource, action,
      } }, { upsert: true });
      // Existing RBAC grants can be intentionally restricted. Never re-grant
      // revoked permissions when the Supervisor restarts.
      if (seeded.upsertedCount === 1) {
        await db.collection("role_permissions").updateOne({ _id: roleId + ":" + permissionId }, {
          $setOnInsert: { role_id: roleId, permission_id: permissionId },
        }, { upsert: true });
      }
    }
    if (seeded.upsertedCount === 1) {
      const completed = await db.collection("roles").updateOne({ _id: roleId, identity_seed_pending: true },
        { $unset: { identity_seed_pending: "" } });
      if (completed.matchedCount !== 1) throw new Error("Role initialization marker changed");
    }
  }
  // Recover durable, user-scoped operations only when no administrative writer
  // is active. A crashed writer's persistent mutex requires manual release.
  if (await db.collection("users").findOne({ identity_pending: { $exists: true } }, { projection: { _id: 1 } })) {
    await createUserManagement(db).guarded(async () => {});
  }
}

function createUserManagement(db) {
  const users = db.collection("users");
  async function rolesFor(user) {
    if (Array.isArray(user.role_codes)) return user.role_codes;
    const assignments = await db.collection("user_roles").find({ user_id: user._id }).limit(100).toArray();
    const roles = await db.collection("roles").find({ _id: { $in: assignments.map(a => a.role_id) } }).limit(100).toArray();
    return roles.map(r => r.code).filter(code => Object.hasOwn(BUILTIN_ROLES, code));
  }
  async function publicUser(user) {
    return { user_id: user._id, username: user.username, account_status: user.account_status,
      roles: [...new Set(await rolesFor(user))].sort(), revision: user.revision ?? 1,
      created_at: user.created_at ?? null, updated_at: user.updated_at ?? null, last_login_at: user.last_login_at ?? null };
  }
  async function record(id) {
    if (!UUID.test(id)) fail(422, "Invalid account identifier");
    const user = await users.findOne({ _id: id.toLowerCase(), account_status: { $ne: "DELETED" } });
    if (!user) fail(404, "User not found");
    return user;
  }
  async function legacyPermissions(user) {
    const links = await db.collection("user_roles").find({ user_id: user._id }).limit(100).toArray();
    const roleDocs = await db.collection("roles")
      .find({ _id: { $in: links.map(link => link.role_id) } }).limit(100).toArray();
    // Missing or unrecognized historical roles must not count as a usable
    // administrator in the last-admin protection.
    if (roleDocs.length !== new Set(links.map(link => link.role_id)).size ||
        roleDocs.some(role => !Object.hasOwn(BUILTIN_ROLES, role.code))) return new Set();
    const known = roleDocs;
    const grants = await db.collection("role_permissions")
      .find({ role_id: { $in: known.map(role => role._id) } }).limit(500).toArray();
    const permissions = await db.collection("permissions")
      .find({ _id: { $in: grants.map(grant => grant.permission_id) } }).limit(500).toArray();
    const permitted = new Set(known.flatMap(role => BUILTIN_ROLES[role.code]));
    return new Set(permissions.map(permission => permission.code).filter(code => permitted.has(code)));
  }
  async function canManageUsers(user) {
    if (!user || user.account_status !== "ACTIVE" || user.deleted_at) return false;
    const codes = await rolesFor(user);
    if (!codes.includes("ADMIN")) return false;
    return Array.isArray(user.role_codes) ? codes.every(code => Object.hasOwn(BUILTIN_ROLES, code))
      : (await legacyPermissions(user)).has("users.manage");
  }
  // A role assignment is historical data. Retain its _id, assigned_at and
  // metadata if the role code is retained; only add/remove actual differences.
  async function syncRoles(id, desired) {
    const links = await db.collection("user_roles").find({ user_id: id }).limit(100).toArray();
    const roleDocs = await db.collection("roles")
      .find({ _id: { $in: links.map(link => link.role_id) } }).limit(100).toArray();
    const byId = new Map(roleDocs.map(role => [role._id, role.code]));
    const retained = new Set();
    for (const link of links) {
      const code = byId.get(link.role_id);
      if (desired.includes(code)) retained.add(code);
      else await db.collection("user_roles").deleteOne({ _id: link._id, user_id: id });
    }
    for (const code of desired) {
      if (retained.has(code)) continue;
      const roleId = uid("role", code);
      await db.collection("user_roles").updateOne({ user_id: id, role_id: roleId }, {
        $setOnInsert: { _id: id + ":" + roleId, user_id: id, role_id: roleId, assigned_at: now() },
      }, { upsert: true });
    }
  }
  async function reconcilePending() {
    // Limit the scan and fail rather than treating an incomplete scan as done.
    const pending = await users.find({ identity_pending: { $exists: true } }).limit(1001).toArray();
    if (pending.length > 1000) throw new Error("Identity reconciliation requires operator review");
    for (const user of pending) {
      const marker = user.identity_pending;
      if (!marker || marker.revision !== user.revision ||
          typeof marker.sync_roles !== "boolean" ||
          (marker.sync_roles && (!Array.isArray(user.role_codes) ||
            user.role_codes.some(code => !Object.hasOwn(BUILTIN_ROLES, code))))) {
        throw new Error("Inconsistent identity recovery marker");
      }
      // Revision mismatch prevents old cookies from regaining access even when
      // session removal fails. Introspection also denies pending identities.
      await db.collection("sessions").deleteMany({ user_id: user._id });
      if (marker.sync_roles) await syncRoles(user._id, user.role_codes);
      const done = await users.updateOne({
        _id: user._id, revision: marker.revision, identity_pending: marker,
      }, { $unset: { identity_pending: "" } });
      if (done.matchedCount !== 1) throw new Error("Identity reconciliation raced with another writer");
    }
  }
  async function create(payload) {
    fields(payload, ["username", "password", "roles"], ["username", "password", "roles"]);
    const key = usernameKey(payload.username);
    if (!key) fail(422, "Invalid account identifier");
    const roles = validateRoles(payload.roles);
    const encoded = await hashPassword(payload.password);
    const stamp = now();
    const user = { _id: randomUUID(), username: key, username_key: key, email: null,
      password_hash: encoded, oidc_issuer: null, oidc_subject: null, account_status: "ACTIVE",
      created_at: stamp, updated_at: stamp, last_login_at: null, revision: 1, role_codes: roles,
      deleted_at: null, identity_pending: { revision: 1, sync_roles: true } };
    await users.insertOne(user);
    // The marker is persisted atomically with the account: a failed projection
    // can be replayed after restart without creating a second account.
    await reconcilePending();
    return publicUser(user);
  }
  // No automatic lease stealing: a suspended writer must never resume after
  // another worker has stolen its lock. A crash leaves a fail-closed mutex;
  // recovery requires stopping all identity writers before clearing its owner.
  async function guarded(operation) {
    const mutex = db.collection("identity_admin_mutex");
    const owner = randomUUID();
    try {
      await mutex.findOneAndUpdate({ _id: "admin", owner: { $exists: false } }, {
        $set: { owner, acquired_at: now() }, $unset: { expires_at: "" },
      }, { upsert: true, returnDocument: "after" });
    } catch (error) {
      if (error.code === 11000) fail(409, "Account administration busy; retry later");
      throw error;
    }
    try {
      await reconcilePending();
      return await operation();
    } finally {
      await mutex.updateOne({ _id: "admin", owner }, { $unset: { owner: "", acquired_at: "" } });
    }
  }
  async function mutate(id, expected, actor, payload, kind, reauthorize) {
    let encoded;
    if (kind === "password") {
      fields(payload, ["password"], ["password"]);
      encoded = await hashPassword(payload.password);
    } else if (kind === "patch") {
      fields(payload, ["username", "roles", "account_status"]);
      if (!Object.keys(payload).length || Object.values(payload).some(value => value === null)) fail(422, "Empty or null update");
      if (payload.username !== undefined && !usernameKey(payload.username)) fail(422, "Invalid account identifier");
      if (payload.roles !== undefined) validateRoles(payload.roles);
      if (payload.account_status !== undefined && !["ACTIVE", "DISABLED"].includes(payload.account_status)) fail(422, "Invalid account status");
    }
    return guarded(async () => {
      // Recheck the actor under the same mutex as all identity mutations.
      if (reauthorize) await reauthorize();
      const current = await record(id);
      if ((current.revision ?? 1) !== expected) fail(412, "Revision changed");
      const oldRoles = await rolesFor(current);
      const roles = kind === "delete" ? [] : payload.roles ?? oldRoles;
      const status = kind === "delete" ? "DELETED" : payload.account_status ?? current.account_status;
      const rolesChanged = kind === "delete" || (kind === "patch" && payload.roles !== undefined &&
        (roles.length !== oldRoles.length || roles.some(role => !oldRoles.includes(role))));
      if (rolesChanged && kind !== "delete" && !Array.isArray(current.role_codes)) {
        // Retaining a restricted legacy role while converting the whole account
        // to built-in grants would silently broaden its permissions.
        const granted = await legacyPermissions(current);
        const retained = oldRoles.filter(role => roles.includes(role));
        if (retained.some(role => BUILTIN_ROLES[role].some(permission => !granted.has(permission)))) {
          fail(409, "Restricted legacy roles require explicit migration review");
        }
      }
      if (kind !== "password") {
        if (current._id === actor && (status !== "ACTIVE" || !roles.includes("ADMIN"))) fail(409, "Cannot disable or demote the current administrator");
        if (current.account_status === "ACTIVE" && await canManageUsers(current) &&
            (status !== "ACTIVE" || !roles.includes("ADMIN"))) {
          let admins = 0;
          for await (const user of users.find({ account_status: "ACTIVE", deleted_at: null })) {
            if (user._id !== current._id && !user.identity_pending &&
                Number.isSafeInteger(user.revision ?? 1) && (user.revision ?? 1) >= 1 &&
                hasValidPasswordHash(user.password_hash) && await canManageUsers(user)) admins++;
          }
          if (admins === 0) fail(409, "Cannot remove the last active administrator");
        }
      }
      const changes = { updated_at: now(), revision: expected + 1,
        identity_pending: { revision: expected + 1, sync_roles: rolesChanged } };
      if (kind === "password") changes.password_hash = encoded;
      else {
        changes.account_status = status;
        // Never modernize a restricted legacy account as a side effect of a
        // username/status change or a no-op roles update.
        if (rolesChanged) changes.role_codes = [...roles].sort();
        if (payload.username !== undefined) changes.username = changes.username_key = usernameKey(payload.username);
        if (kind === "delete") Object.assign(changes, { password_hash: null, deleted_at: now() });
      }
      const guard = Object.hasOwn(current, "revision") ? { revision: current.revision } : { revision: { $exists: false } };
      const updated = await users.findOneAndUpdate({ _id: current._id, account_status: { $ne: "DELETED" }, ...guard },
        { $set: changes }, { returnDocument: "after" });
      if (!updated) fail(412, "Revision changed");
      await reconcilePending();
      return publicUser(updated);
    });
  }
  return {
    create, mutate, guarded,
    get: async id => publicUser(await record(id)),
    list: async (skip, limit) => Promise.all((await users.find({ account_status: { $ne: "DELETED" } })
      .sort({ username_key: 1, _id: 1 }).skip(skip).limit(limit).toArray()).map(publicUser)),
  };
}

async function bootstrapAdmin(db, username, password) {
  if (!usernameKey(username)) fail(422, "Invalid account identifier");
  validatePassword(password);
  const management = createUserManagement(db);
  return management.guarded(async () => {
    if (await db.collection("users").countDocuments({})) fail(409, "An account already exists: bootstrap forbidden");
    // A previous crash may have left only the marker. With no users and a
    // safely acquired administrative mutex, retry is allowed and idempotent.
    await db.collection("auth_bootstrap").updateOne({ _id: "initial-admin" }, {
      $setOnInsert: { created_at: now() },
    }, { upsert: true });
    return management.create({ username, password, roles: ["ADMIN"] });
  });
}

module.exports = { createUserManagement, initializeIdentity, bootstrapAdmin, uid, revision, fail };
