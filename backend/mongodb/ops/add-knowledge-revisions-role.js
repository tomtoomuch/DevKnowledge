/* Explicit migration after backup/restore. Only extends the known KMS role by
 * append-only history access; preserves every existing grant and user. */
(() => {
  const name = process.env.MONGODB_DATABASE;
  const role = database.getRole("kmsBusinessOwner", {showPrivileges: true});
  const user = database.getUser(process.env.MONGODB_KMS_USERNAME);
  if (!name || database.getName() !== name || !role || role.roles.length || !user ||
      user.roles.length !== 1 || user.roles[0].role !== "kmsBusinessOwner" || user.roles[0].db !== name) {
    throw Error("Expected restricted KMS owner required");
  }
  const actions = ["find", "insert", "createIndex", "createCollection", "listIndexes"];
  const existing = role.privileges.filter(p => p.resource.db === name && p.resource.collection === "knowledge_revisions");
  if (existing.length) {
    if (existing.length !== 1 || [...existing[0].actions].sort().join() !== [...actions].sort().join()) {
      throw Error("Unexpected revision privileges; manual review required");
    }
  }
  // Refuse a broad or unrecognized role instead of normalizing existing grants.
  const expected = new Set(["knowledge_items", "knowledge_types", "tags", "technologies", "technology_versions", "relation_types", "knowledge_relations"]);
  const normal = ["find", "insert", "update", "remove", "createIndex", "createCollection", "listIndexes"].sort().join();
  const business = role.privileges.filter(p => !(p.resource.db === name && p.resource.collection === "knowledge_revisions"));
  if (business.length !== expected.size || business.some(p => p.resource.db !== name ||
      !expected.delete(p.resource.collection) || [...p.actions].sort().join() !== normal) || expected.size) {
    throw Error("Unexpected KMS role; manual review required");
  }
  if (existing.length) {
    print("Knowledge revision privileges already present");
    return;
  }
  database.grantPrivilegesToRole("kmsBusinessOwner", [{resource: {db: name, collection: "knowledge_revisions"}, actions}]);
  print("Append-only knowledge revision access added; existing grants unchanged");
})();
