"use strict";
const { describe, before, after, beforeEach, test } = require("node:test");
const assert = require("node:assert/strict");
const { randomUUID } = require("node:crypto");
const { createUserManagement, initializeIdentity, bootstrapAdmin, uid } = require("../../src/identity-users");
const { createIdentitySessionStore } = require("../../src/identity-sessions");
const uri = process.env.SUPERVISOR_TEST_MONGODB_URI;
const password = "identity-test-password-only";

describe("Identity account mutations on MongoDB", { skip: !uri }, () => {
  let client, db, users, sessions, admin;
  before(async () => {
    const { MongoClient } = require("mongodb");
    client = new MongoClient(uri);
    await client.connect();
    db = client.db("supervisor_users_test_" + randomUUID().replaceAll("-", ""));
    users = createUserManagement(db);
    sessions = createIdentitySessionStore(db);
    await initializeIdentity(db);
  });
  after(async () => { try { if (db) await db.dropDatabase(); } finally { await client?.close(); } });
  beforeEach(async () => {
    for (const name of ["users", "sessions", "user_roles", "auth_bootstrap", "identity_admin_mutex"]) await db.collection(name).deleteMany({});
    admin = await bootstrapAdmin(db, "admin", password);
  });
  test("stable UUIDs preserve KMS RBAC records and bootstrap refuses a second account", async () => {
    const role = await db.collection("roles").findOne({ code: "ADMIN" });
    // Python uuid5(NAMESPACE_URL, 'devknowledge:role:ADMIN').
    assert.equal(role._id, "0816dddf-c89f-54be-87f8-102f6dd0d894");
    await assert.rejects(bootstrapAdmin(db, "admin2", password), error => error.status === 409);
    assert.equal(await db.collection("users").countDocuments({}), 1);
  });
  test("last ADMIN cannot be removed, including legacy role assignments", async () => {
    await db.collection("users").updateOne({ _id: admin.user_id }, { $unset: { role_codes: "", revision: "" } });
    await assert.rejects(users.mutate(admin.user_id, 1, randomUUID(), {}, "delete"), error => error.status === 409);
    assert.deepEqual((await users.get(admin.user_id)).roles, ["ADMIN"]);
  });
  test("parallel demotions leave an active ADMIN and reject stale or busy writes", async () => {
    const second = await users.create({ username: "admin2", password, roles: ["ADMIN"] });
    const result = await Promise.allSettled([
      users.mutate(admin.user_id, 1, randomUUID(), { roles: ["READER"] }, "patch"),
      users.mutate(second.user_id, 1, randomUUID(), { roles: ["READER"] }, "patch"),
    ]);
    assert.equal(result.filter(r => r.status === "fulfilled").length, 1);
    assert.equal(result.filter(r => r.status === "rejected" && r.reason.status === 409).length, 1);
    assert.equal(await db.collection("users").countDocuments({ role_codes: "ADMIN", account_status: "ACTIVE" }), 1);
  });
  test("roles, password and soft deletion invalidate sessions while preserving history", async () => {
    const user = await users.create({ username: "editor", password, roles: ["EDITOR"] });
    const session = await sessions.login({ username: "editor", password });
    const changed = await users.mutate(user.user_id, 1, admin.user_id, { roles: ["READER"] }, "patch");
    assert.equal(changed.revision, 2);
    assert.equal(await sessions.lookupSession("dk_session=" + session.token), null);
    const roleLinks = await db.collection("user_roles").find({ user_id: user.user_id }).toArray();
    assert.deepEqual(roleLinks.map(link => link.role_id), [uid("role", "READER")]);
    await assert.rejects(users.mutate(user.user_id, 1, admin.user_id, {}, "delete"), error => error.status === 412);
    await users.mutate(user.user_id, 2, admin.user_id, { password: "changed-identity-password" }, "password");
    assert.equal(await sessions.login({ username: "editor", password }), null);
    assert.ok(await sessions.login({ username: "editor", password: "changed-identity-password" }));
    await users.mutate(user.user_id, 3, admin.user_id, {}, "delete");
    const stored = await db.collection("users").findOne({ _id: user.user_id });
    assert.equal(stored.account_status, "DELETED");
    assert.equal(stored.password_hash, null);
    assert.ok(stored.created_at);
    assert.equal(await db.collection("sessions").countDocuments({ user_id: user.user_id }), 0);
  });
  test("a crashed writer mutex fails closed without automatic lock stealing", async () => {
    await db.collection("identity_admin_mutex").updateOne({ _id: "admin" }, { $set: {
      owner: "stale-process", expires_at: new Date("2000-01-01"),
    } });
    await assert.rejects(users.mutate(admin.user_id, 1, randomUUID(), {}, "delete"), error => error.status === 409);
    assert.equal((await users.get(admin.user_id)).account_status, "ACTIVE");
  });

  test("a username/status/password update retains assignment identity and timestamps", async () => {
    const member = await users.create({ username: "original", password, roles: ["EDITOR"] });
    const before = await db.collection("user_roles").find({ user_id: member.user_id }).toArray();
    assert.equal(before.length, 1);
    await users.mutate(member.user_id, 1, admin.user_id, { username: "renamed" }, "patch");
    await users.mutate(member.user_id, 2, admin.user_id, { account_status: "DISABLED" }, "patch");
    await users.mutate(member.user_id, 3, admin.user_id, { account_status: "ACTIVE" }, "patch");
    await users.mutate(member.user_id, 4, admin.user_id, { password: "synthetic-changed-password" }, "password");
    assert.deepEqual(await db.collection("user_roles").find({ user_id: member.user_id }).toArray(), before);
    assert.deepEqual((await users.get(member.user_id)).roles, ["EDITOR"]);
  });

  test("role changes are differential and rerunning reconciliation preserves retained associations", async () => {
    const member = await users.create({ username: "membership", password, roles: ["READER"] });
    const [original] = await db.collection("user_roles").find({ user_id: member.user_id }).toArray();
    await users.mutate(member.user_id, 1, admin.user_id, { roles: ["READER", "EDITOR"] }, "patch");
    let links = await db.collection("user_roles").find({ user_id: member.user_id }).toArray();
    assert.equal(links.length, 2);
    assert.deepEqual(links.find(item => item.role_id === original.role_id), original);
    const editor = links.find(item => item.role_id === uid("role", "EDITOR"));
    assert.ok(editor?.assigned_at);
    await users.mutate(member.user_id, 2, admin.user_id, { roles: ["EDITOR"] }, "patch");
    links = await db.collection("user_roles").find({ user_id: member.user_id }).toArray();
    assert.equal(links.length, 1);
    assert.deepEqual(links[0], editor);
    await initializeIdentity(db);
    assert.deepEqual(await db.collection("user_roles").find({ user_id: member.user_id }).toArray(), [editor]);
  });

  test("reinitialization does not restore an intentionally revoked built-in permission", async () => {
    const roleId = uid("role", "READER");
    const permissionId = uid("permission", "knowledge.read");
    const key = roleId + ":" + permissionId;
    const grants = db.collection("role_permissions");
    assert.ok(await grants.findOne({ _id: key }));
    try {
      await grants.deleteOne({ _id: key });
      await initializeIdentity(db);
      assert.equal(await grants.findOne({ _id: key }), null);
    } finally {
      // Keep tests isolated: the test only removes synthetic fixture data.
      await grants.updateOne({ _id: key }, {
        $setOnInsert: { role_id: roleId, permission_id: permissionId },
      }, { upsert: true });
    }
  });

  test("restricted historical ADMIN retains its graph permissions through admin edits and restart", async () => {
    const legacy = await users.create({ username: "legacy", password, roles: ["ADMIN"] });
    const legacyRole = "synthetic-restricted-admin";
    const assignment = { _id: "synthetic-assignment", user_id: legacy.user_id,
      role_id: legacyRole, assigned_at: new Date("2020-01-02T03:04:05Z"), note: "historical" };
    await db.collection("roles").insertOne({ _id: legacyRole, code: "ADMIN" });
    await db.collection("role_permissions").insertOne({
      _id: "synthetic-legacy-grant", role_id: legacyRole,
      permission_id: uid("permission", "knowledge.read"),
    });
    await db.collection("user_roles").deleteMany({ user_id: legacy.user_id });
    await db.collection("user_roles").insertOne(assignment);
    await db.collection("users").updateOne({ _id: legacy.user_id }, { $unset: { role_codes: "" } });
    const beforeSession = await sessions.login({ username: "legacy", password });
    assert.deepEqual(beforeSession.principal.permissions, ["knowledge.read"]);
    await initializeIdentity(db);
    await users.mutate(legacy.user_id, 1, admin.user_id, { username: "legacy-updated" }, "patch");
    const updated = await db.collection("users").findOne({ _id: legacy.user_id });
    assert.equal(Object.hasOwn(updated, "role_codes"), false);
    assert.deepEqual(await db.collection("user_roles").find({ user_id: legacy.user_id }).toArray(), [assignment]);
    const afterSession = await sessions.login({ username: "legacy-updated", password });
    assert.deepEqual(afterSession.principal.permissions, ["knowledge.read"]);
    await assert.rejects(users.mutate(legacy.user_id, 2, admin.user_id, {
      roles: ["ADMIN", "EDITOR"],
    }, "patch"), error => error.status === 409);
    // A restricted ADMIN is not the last *effective* administrator.
    await users.mutate(legacy.user_id, 2, admin.user_id, { roles: ["READER"] }, "patch");
    assert.deepEqual((await users.get(legacy.user_id)).roles, ["READER"]);
    await assert.rejects(users.mutate(admin.user_id, 1, randomUUID(), {
      roles: ["READER"],
    }, "patch"), error => error.status === 409);
  });

  test("failed session cleanup persists a fail-closed marker and is replayed after restart", async () => {
    const member = await users.create({ username: "resumable", password, roles: ["READER"] });
    const issued = await sessions.login({ username: "resumable", password });
    let failOnce = true;
    const flaky = { collection(name) {
      const col = db.collection(name);
      return name === "sessions" ? {
        deleteMany: async (...args) => {
          if (failOnce) { failOnce = false; throw new Error("synthetic session outage"); }
          return col.deleteMany(...args);
        },
      } : col;
    } };
    await assert.rejects(createUserManagement(flaky).mutate(member.user_id, 1, admin.user_id, {
      username: "resumable-new",
    }, "patch"), /synthetic session outage/);
    const intermediate = await db.collection("users").findOne({ _id: member.user_id });
    assert.equal(intermediate.revision, 2);
    assert.deepEqual(intermediate.identity_pending, { revision: 2, sync_roles: false });
    assert.equal(await sessions.lookupSession("dk_session=" + issued.token), null);
    assert.equal(await sessions.login({ username: "resumable-new", password }), null);
    await initializeIdentity(db);
    const recovered = await db.collection("users").findOne({ _id: member.user_id });
    assert.equal(recovered.identity_pending, undefined);
    assert.equal(await db.collection("sessions").countDocuments({ user_id: member.user_id }), 0);
    assert.ok(await sessions.login({ username: "resumable-new", password }));
    await initializeIdentity(db); // idempotent replay
    assert.deepEqual((await users.get(member.user_id)).roles, ["READER"]);
  });

  test("interrupted role projection is replayed without duplicates or privilege restoration", async () => {
    const member = await users.create({ username: "role-retry", password, roles: ["EDITOR"] });
    let failOnce = true;
    const flaky = { collection(name) {
      const col = db.collection(name);
      return name === "user_roles" ? {
        find: (...args) => col.find(...args),
        deleteOne: (...args) => col.deleteOne(...args),
        updateOne: async (...args) => {
          if (failOnce) { failOnce = false; throw new Error("synthetic projection outage"); }
          return col.updateOne(...args);
        },
      } : col;
    } };
    await assert.rejects(createUserManagement(flaky).mutate(member.user_id, 1, admin.user_id, {
      roles: ["READER"],
    }, "patch"), /synthetic projection outage/);
    assert.deepEqual((await db.collection("users").findOne({ _id: member.user_id })).identity_pending,
      { revision: 2, sync_roles: true });
    assert.equal(await sessions.login({ username: "role-retry", password }), null);
    await initializeIdentity(db);
    assert.deepEqual((await users.get(member.user_id)).roles, ["READER"]);
    assert.deepEqual((await db.collection("user_roles").find({ user_id: member.user_id }).toArray())
      .map(row => row.role_id), [uid("role", "READER")]);
    await initializeIdentity(db);
    assert.equal(await db.collection("user_roles").countDocuments({ user_id: member.user_id }), 1);
  });

  test("interrupted account creation is reconciled without a duplicate account", async () => {
    let failOnce = true;
    const flaky = { collection(name) {
      const col = db.collection(name);
      return name === "user_roles" ? {
        find: (...args) => col.find(...args),
        deleteOne: (...args) => col.deleteOne(...args),
        updateOne: async (...args) => {
          if (failOnce) { failOnce = false; throw new Error("synthetic create projection outage"); }
          return col.updateOne(...args);
        },
      } : col;
    } };
    await assert.rejects(createUserManagement(flaky).create({
      username: "create-retry", password, roles: ["READER"],
    }), /synthetic create projection outage/);
    const intermediate = await db.collection("users").findOne({ username_key: "create-retry" });
    assert.ok(intermediate);
    assert.deepEqual(intermediate.identity_pending, { revision: 1, sync_roles: true });
    assert.equal(await sessions.login({ username: "create-retry", password }), null);
    await initializeIdentity(db);
    const account = await db.collection("users").findOne({ username_key: "create-retry" });
    assert.equal(account._id, intermediate._id);
    assert.equal(account.identity_pending, undefined);
    assert.equal(await db.collection("users").countDocuments({ username_key: "create-retry" }), 1);
    assert.equal(await db.collection("user_roles").countDocuments({ user_id: account._id }), 1);
    assert.ok(await sessions.login({ username: "create-retry", password }));
  });

  test("bootstrap retries an orphaned one-time marker without creating duplicate admins", async () => {
    await db.collection("users").deleteMany({});
    await db.collection("user_roles").deleteMany({});
    // beforeEach left the old bootstrap marker, modeling a crash before insert.
    const rescued = await bootstrapAdmin(db, "recovered-admin", password);
    assert.equal(rescued.username, "recovered-admin");
    assert.equal(await db.collection("users").countDocuments({}), 1);
    await assert.rejects(bootstrapAdmin(db, "again", password), error => error.status === 409);
  });


  test("interrupted new role seeding is detected without restoring revoked grants", async () => {
    const isolated = client.db("supervisor_seed_test_" + randomUUID().replaceAll("-", ""));
    try {
      let count = 0;
      const interrupted = { collection(name) {
        const col = isolated.collection(name);
        if (name !== "role_permissions") return col;
        return new Proxy(col, { get(target, prop) {
          if (prop === "updateOne") return async (...args) => {
            if (++count === 2) throw new Error("synthetic seed interruption");
            return target.updateOne(...args);
          };
          const value = target[prop];
          return typeof value === "function" ? value.bind(target) : value;
        } });
      } };
      await assert.rejects(initializeIdentity(interrupted), /synthetic seed interruption/);
      const roleId = uid("role", "ADMIN");
      assert.equal((await isolated.collection("roles").findOne({ _id: roleId })).identity_seed_pending, true);
      const partial = await isolated.collection("role_permissions").find({ role_id: roleId }).toArray();
      assert.equal(partial.length, 1);
      await assert.rejects(initializeIdentity(isolated), /Incomplete built-in role initialization/);
      assert.deepEqual(await isolated.collection("role_permissions").find({ role_id: roleId }).toArray(), partial);
      // Operator explicitly accepts the restricted graph after reviewing it.
      await isolated.collection("roles").updateOne({ _id: roleId }, { $unset: { identity_seed_pending: "" } });
      await initializeIdentity(isolated);
      assert.deepEqual(await isolated.collection("role_permissions").find({ role_id: roleId }).toArray(), partial);
    } finally { await isolated.dropDatabase(); }
  });

  test("startup fails closed with pending identity and persistent mutex until operator recovery", async () => {
    const { startIdentityAuthority } = require("../../src/identity-runtime");
    const member = await users.create({ username: "pending-restart", password, roles: ["READER"] });
    const old = await sessions.login({ username: "pending-restart", password });
    const other = await sessions.login({ username: "admin", password });
    await db.collection("users").updateOne({ _id: member.user_id }, { $set: {
      revision: 2, identity_pending: { revision: 2, sync_roles: false },
    } });
    await db.collection("identity_admin_mutex").updateOne({ _id: "admin" }, { $set: {
      owner: "synthetic-crashed-writer", acquired_at: new Date("2020-01-01"),
    } });
    let closed = 0;
    class TestClient {
      async connect() {}
      db() { return db; }
      async close() { closed++; }
    }
    const options = { mode: "active", MongoClient: TestClient, peerGuard: async () => true,
      config: { MONGODB_USERNAME: "synthetic", MONGODB_PASSWORD: "synthetic",
        MONGODB_DATABASE: db.databaseName, MONGODB_AUTH_SOURCE: "admin",
        SUPERVISOR_GATEWAY_KEY: "a".repeat(64), SUPERVISOR_KMS_TOKEN_KEY: "b".repeat(64) } };
    await assert.rejects(startIdentityAuthority(options), /Supervisor identity database unavailable/);
    assert.equal(closed, 1);
    assert.equal((await db.collection("identity_admin_mutex").findOne({ _id: "admin" })).owner,
      "synthetic-crashed-writer");
    assert.equal(await sessions.lookupSession("dk_session=" + old.token), null);
    assert.ok(await sessions.lookupSession("dk_session=" + other.token));
    await assert.rejects(users.mutate(admin.user_id, 1, randomUUID(), { username: "blocked-admin" }, "patch"),
      error => error.status === 409);
    // Simulated operator action in this isolated DB, after all writers stopped.
    await db.collection("identity_admin_mutex").updateOne({ _id: "admin", owner: "synthetic-crashed-writer" },
      { $unset: { owner: "", acquired_at: "", expires_at: "" } });
    const recovered = await startIdentityAuthority(options);
    try {
      assert.equal(typeof recovered.identityHandler, "function");
      assert.equal((await db.collection("users").findOne({ _id: member.user_id })).identity_pending, undefined);
      assert.equal(await sessions.lookupSession("dk_session=" + old.token), null);
      assert.ok(await sessions.lookupSession("dk_session=" + other.token));
      assert.ok(await sessions.login({ username: "pending-restart", password }));
    } finally { await recovered.close(); }
  });

  test("last login-capable ADMIN is protected against missing or malformed backup credentials", async () => {
    const backup = await users.create({ username: "backup-admin", password, roles: ["ADMIN"] });
    const actor = randomUUID();
    await db.collection("users").updateOne({ _id: backup.user_id }, { $unset: { password_hash: "" } });
    assert.equal(await sessions.login({ username: "backup-admin", password }), null);
    await assert.rejects(users.mutate(admin.user_id, 1, actor, { roles: ["READER"] }, "patch"),
      error => error.status === 409);
    await db.collection("users").updateOne({ _id: backup.user_id }, { $set: { password_hash: "invalid" } });
    assert.equal(await sessions.login({ username: "backup-admin", password }), null);
    await assert.rejects(users.mutate(admin.user_id, 1, actor, { account_status: "DISABLED" }, "patch"),
      error => error.status === 409);
    await users.mutate(backup.user_id, 1, actor, { password }, "password");
    assert.ok((await sessions.login({ username: "backup-admin", password })).principal.permissions.includes("users.manage"));
    assert.deepEqual((await users.mutate(admin.user_id, 1, actor, { roles: ["READER"] }, "patch")).roles, ["READER"]);
  });

});
