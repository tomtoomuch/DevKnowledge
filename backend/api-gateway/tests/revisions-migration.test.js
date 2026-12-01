const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const script = fs.readFileSync(path.resolve(__dirname, '../../mongodb/ops/add-knowledge-revisions-role.js'), 'utf8');
const actions = ['find', 'insert', 'update', 'remove', 'createIndex', 'createCollection', 'listIndexes'];
const collections = ['knowledge_items', 'knowledge_types', 'tags', 'technologies', 'technology_versions', 'relation_types', 'knowledge_relations'];
const history = { resource: { db: 'fixture', collection: 'knowledge_revisions' },
  actions: ['find', 'insert', 'createIndex', 'createCollection', 'listIndexes'] };

function fixture(extra = []) {
  const role = { roles: [], privileges: [...collections.map(collection => ({
    resource: { db: 'fixture', collection }, actions: [...actions],
  })), ...extra] };
  const database = { getName: () => 'fixture', getRole: () => role,
    getUser: () => ({ roles: [{ db: 'fixture', role: 'kmsBusinessOwner' }] }),
    grantPrivilegesToRole: jest.fn() };
  return { database, run: () => vm.runInNewContext(script, { database, print: () => {},
    process: { env: { MONGODB_DATABASE: 'fixture', MONGODB_KMS_USERNAME: 'kms' } } }) };
}

test('migration adds only append-only history privileges and accepts idempotent replay', () => {
  const initial = fixture();
  initial.run();
  expect(initial.database.grantPrivilegesToRole).toHaveBeenCalledWith('kmsBusinessOwner', [history]);
  const migrated = fixture([history]);
  migrated.run();
  expect(migrated.database.grantPrivilegesToRole).not.toHaveBeenCalled();
});

test('migration rejects unknown grants even when history privileges already exist', () => {
  for (const extra of [[{ ...history, actions: [...history.actions, 'remove'] }],
    [{ ...history, resource: { db: 'unexpected', collection: 'knowledge_revisions' } }],
    [history, { resource: { db: 'fixture', collection: '' }, actions: ['find'] }]]) {
    const invalid = fixture(extra);
    expect(invalid.run).toThrow(/Unexpected/);
    expect(invalid.database.grantPrivilegesToRole).not.toHaveBeenCalled();
  }
});
