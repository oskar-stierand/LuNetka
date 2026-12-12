import test from 'node:test';
import assert from 'node:assert/strict';
import { knownAddresses, isKnown, lanNodes, linkFor, tailscaleAdditions } from '../src/lib/discover.js';

test('knownAddresses collects addresses and monitor targets', () => {
  const k = knownAddresses([{ address: ' 192.168.0.1 ' }, { monitor: { target: 'NAS.local' } }, {}]);
  assert.ok(isKnown(k, '192.168.0.1'));
  assert.ok(isKnown(k, 'x', 'nas.local'));
  assert.ok(!isKnown(k, '192.168.0.2', ''));
});

test('linkFor', () => {
  assert.equal(linkFor('phone'), 'wifi');
  assert.equal(linkFor('nas'), 'cable');
});

test('lanNodes builds ping-checked children with unique ids', () => {
  const nodes = lanNodes([
    { ip: '192.168.0.10', name: 'NAS', type: 'nas', manufacturer: 'Synology', model: 'DS220+' },
    { ip: '192.168.0.11', name: 'NAS', type: 'phone' },
    { ip: '192.168.0.12', name: '', type: 'other' },
  ], 'router', ['nas']);
  assert.deepEqual(nodes.map((n) => [n.id, n.name, n.link.kind, n.address]), [
    ['nas-2', 'NAS', 'cable', '192.168.0.10'],
    ['nas-3', 'NAS', 'wifi', '192.168.0.11'],
    ['192-168-0-12', '192.168.0.12', 'cable', '192.168.0.12'],
  ]);
  assert.equal(nodes[0].meta, 'Synology DS220+');
  assert.deepEqual(nodes[0].monitor, { type: 'ping' });
  assert.equal(nodes[0].parent, 'router');
});

test('tailscaleAdditions reuses an existing tailnet node', () => {
  const cfg = { sites: [{ id: 'ts' }], nodes: [{ id: 'tailnet', type: 'tailscale', site: 'ts' }] };
  const r = tailscaleAdditions([{ name: 'truenas', ip: '100.1.1.3', type: 'nas' }], cfg, { tailscale: 'Tailscale' });
  assert.deepEqual(r.sites, []);
  assert.deepEqual(r.nodes, [{ id: 'truenas', type: 'nas', name: 'truenas', parent: 'tailnet',
    link: { kind: 'tailscale', label: '100.1.1.3' }, address: '100.1.1.3', monitor: { type: 'tailscale' } }]);
});

test('tailscaleAdditions creates a location when there is no tailnet', () => {
  const cfg = { sites: [{ id: 'tailscale' }], nodes: [{ id: 'r', type: 'router', site: 'tailscale' }] };
  const r = tailscaleAdditions([{ name: 'Phone', ip: '100.1.1.2', type: 'phone' }], cfg, { tailscale: 'Tailscale' });
  assert.deepEqual(r.sites, [{ id: 'tailscale-2', name: 'Tailscale', position: 'bottom' }]);
  assert.equal(r.nodes[0].type, 'tailscale');
  assert.equal(r.nodes[0].site, 'tailscale-2');
  assert.equal(r.nodes[1].parent, r.nodes[0].id);
});
