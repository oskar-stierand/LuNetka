import test from 'node:test';
import assert from 'node:assert/strict';
import { cleanNode, newMonitor } from '../src/lib/editing.js';
import { isActive } from '../src/lib/flow.js';
import { LINK_LOOKS, legendLooks } from '../src/lib/links.js';
import { canPull, targetsFor } from '../src/lib/wiring.js';

test('a device keeps the identifier of its Pangolin site, an empty one is not saved', () => {
  const n = { id: 'a', type: 'server', name: 'A', site: 's' };
  assert.equal(cleanNode({ ...n, pangolin: ' unraid ' }).pangolin, 'unraid');
  assert.ok(!('pangolin' in cleanNode({ ...n, pangolin: '' })));
});

test('the check of the Pangolin server needs no address', () => {
  assert.deepEqual(cleanNode({ id: 'p', type: 'pangolin', name: 'P', site: 's', monitor: newMonitor('pangolin') }).monitor,
    { type: 'pangolin' });
});

test('the line follows the tunnel of its own layer', () => {
  const status = { p: { state: 'online' }, a: { state: 'online', tailscale: { state: 'online' }, pangolin: { state: 'down' } } };
  assert.equal(isActive({ a: 'p', b: 'a', kind: 'pangolin', vpn: true }, status), false);
  assert.equal(isActive({ a: 'p', b: 'a', kind: 'tailscale', vpn: true }, status), true);
});

test('Pangolin is in the legend only when it is on the map, and never a link to pick', () => {
  assert.ok(!LINK_LOOKS.includes('pangolin') && !legendLooks(false).includes('pangolin') && legendLooks(true).includes('pangolin'));
});

test('no cable is led to or from the Pangolin node', () => {
  const nodes = [{ id: 'r', type: 'router' }, { id: 'p', type: 'pangolin' }, { id: 'a', type: 'nas', parent: 'r' }];
  assert.equal(canPull(nodes[1]), false);
  assert.deepEqual([...targetsFor(nodes, 'a')], ['r']);
});
