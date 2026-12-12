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

import { applyMatch, needsAction } from '../src/lib/tailnet.js';

const TS_CFG = {
  nodes: [
    { id: 'nas', name: 'True NAS', address: '192.168.0.210', parent: 'r' },
    { id: 'ha', name: 'Home Assistant', address: '100.70.20.2', parent: 'sw' },
    { id: 'tailnet', type: 'tailscale', site: 'ts' },
    { id: 'ts-ha', name: 'homeassistant', parent: 'tailnet', address: '100.70.20.2' },
  ],
  links: [{ a: 'ts-ha', b: 'nas', kind: 'tailscale' }],
};
const HA = { node: 'ha', match: 'address', linked: true, duplicate: 'ts-ha', peer: { name: 'homeassistant', ip: '100.70.20.2' } };
const NAS = { node: 'nas', match: 'name', linked: false, duplicate: null, peer: { name: 'truenas', ip: '100.70.10.10' } };

test('needsAction: duplicates and name matches need a decision', () => {
  assert.ok(needsAction(HA, TS_CFG.nodes));
  assert.ok(needsAction(NAS, TS_CFG.nodes));
  assert.ok(!needsAction(NAS, TS_CFG.nodes, new Set(['nas|truenas'])));
  assert.ok(!needsAction({ ...HA, duplicate: null }, TS_CFG.nodes)); // sure match, nothing to do
});

test('applyMatch merges a duplicate and links by name', () => {
  const merged = applyMatch(TS_CFG, HA);
  assert.deepEqual(merged.nodes.map((n) => n.id), ['nas', 'ha', 'tailnet']);
  assert.equal(merged.nodes[1].tailscale, '100.70.20.2');
  assert.deepEqual(merged.links, []);
  assert.ok(!needsAction(HA, merged.nodes));
  const linked = applyMatch(TS_CFG, NAS);
  assert.equal(linked.nodes[0].tailscale, '100.70.10.10');
  assert.ok(!needsAction(NAS, linked.nodes));
});

test('applyMatch keeps a duplicate that has devices below it', () => {
  const cfg = { nodes: [...TS_CFG.nodes, { id: 'child', parent: 'ts-ha' }], links: [] };
  assert.ok(applyMatch(cfg, HA).nodes.some((n) => n.id === 'ts-ha'));
});
