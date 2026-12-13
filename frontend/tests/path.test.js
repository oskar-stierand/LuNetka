import { test } from 'node:test';
import assert from 'node:assert/strict';
import { litPath } from '../src/lib/path.js';

// internet → router → {switch → nas, mac}; mac also has a Tailscale line
const parents = { router: 'internet', sw: 'router', nas: 'sw', mac: 'router', ts: null };
const edges = [
  { a: 'internet', b: 'router' },
  { a: 'router', b: 'sw' },
  { a: 'sw', b: 'nas' },
  { a: 'router', b: 'mac' },
  { a: 'ts', b: 'mac' },
];
const parentOf = (id) => parents[id];

test('lights the way up to the top of the tree', () => {
  const { nodes, edges: lit } = litPath('nas', edges, parentOf);
  assert.deepEqual([...nodes].sort(), ['internet', 'nas', 'router', 'sw']);
  assert.deepEqual([...lit].sort(), ['internet|router', 'router|sw', 'sw|nas']);
});

test('keeps direct links (children, extra lines) but not siblings', () => {
  const { nodes, edges: lit } = litPath('mac', edges, parentOf);
  assert.deepEqual([...nodes].sort(), ['internet', 'mac', 'router', 'ts']);
  assert.ok(lit.has('ts|mac') && lit.has('internet|router'));
  assert.ok(!lit.has('router|sw'));
});

test('a parent cycle does not loop forever', () => {
  const cyc = { a: 'b', b: 'a' };
  const { nodes } = litPath('a', [], (id) => cyc[id]);
  assert.deepEqual([...nodes].sort(), ['a', 'b']);
});
