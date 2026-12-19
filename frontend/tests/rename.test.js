import { test } from 'node:test';
import assert from 'node:assert/strict';
import { checkName, MAX_NAME, renamed } from '../src/lib/rename.js';

test('checkName trims and collapses spaces', () => {
  assert.deepEqual(checkName('  Living   room TV ', 'TV'), { ok: true, name: 'Living room TV' });
});

test('checkName rejects an empty or too long name', () => {
  assert.deepEqual(checkName('   ', 'TV'), { ok: false, error: 'rename.empty' });
  assert.deepEqual(checkName('x'.repeat(MAX_NAME + 1), 'TV'), { ok: false, error: 'rename.too_long' });
});

test('checkName: the same name is nothing to save', () => {
  assert.deepEqual(checkName('TV ', 'TV'), { ok: true, same: true, name: 'TV' });
});

test('renamed changes one node and leaves the rest', () => {
  const cfg = { version: 2, sites: [], nodes: [{ id: 'a', name: 'A', type: 'nas' }, { id: 'b', name: 'B' }], links: [] };
  const out = renamed(cfg, 'a', 'NAS');
  assert.deepEqual(out.nodes, [{ id: 'a', name: 'NAS', type: 'nas' }, { id: 'b', name: 'B' }]);
  assert.equal(cfg.nodes[0].name, 'A');
  assert.equal(renamed(cfg, 'gone', 'X'), null);
});
