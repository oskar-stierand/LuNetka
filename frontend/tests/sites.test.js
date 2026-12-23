import { test } from 'node:test';
import assert from 'node:assert/strict';
import { matchNode, siteSubnets, siteSummary, siteTree, stateCounts, tailnetGroup } from '../src/lib/sites.js';

const nodes = [
  { id: 'net', type: 'internet', name: 'Internet', site: 'home' },
  { id: 'router', type: 'router', name: 'Router', parent: 'net', address: '192.168.0.1', monitor: { type: 'ping' },
    link: { kind: 'internet', label: '500 Mbit' }, ports: { lan: 4, wan: 1 } },
  { id: 'nas', type: 'nas', name: 'NAS', parent: 'router', address: '192.168.0.10', monitor: { type: 'ping' } },
  { id: 'sw', type: 'switch', name: 'Switch', parent: 'router', ports: { lan: 8 } },
  { id: 'pc', type: 'desktop', name: 'PC', parent: 'sw', address: '192.168.0.20', monitor: { type: 'ping' }, mac: 'aa:bb:cc:dd:ee:ff' },
  { id: 'cnet', type: 'internet', name: 'LTE - Example Mobile', site: 'cottage' },
  { id: 'ne', type: 'router', name: 'NE200', parent: 'cnet', address: '192.168.50.1', monitor: { type: 'ping' } },
  { id: 'cam', type: 'other', name: 'Cam', parent: 'ne', address: '10.0.5.7', monitor: { type: 'ping' } },
  { id: 'ts', type: 'tailscale', name: 'Tailscale', site: 'tail' },
  { id: 'phone', type: 'phone', name: 'Phone', parent: 'ts', address: '100.70.30.5', monitor: { type: 'tailscale' } },
];

test('siteTree walks the tree in config order with depth', () => {
  assert.deepEqual(siteTree(nodes, 'home').map((x) => [x.node.id, x.depth]),
    [['net', 0], ['router', 1], ['nas', 2], ['sw', 2], ['pc', 3]]);
});

test('siteTree: a device hanging off another location starts a tree here', () => {
  const list = [...nodes, { id: 'remote', name: 'Remote', parent: 'router', site: 'cottage' }];
  assert.deepEqual(siteTree(list, 'cottage').map((x) => [x.node.id, x.depth]),
    [['cnet', 0], ['ne', 1], ['cam', 2], ['remote', 0]]);
});

test('siteSubnets: private /24 networks, not the Tailscale group', () => {
  assert.deepEqual(siteSubnets(nodes, 'home'), ['192.168.0.0/24']);
  assert.deepEqual(siteSubnets(nodes, 'cottage'), ['10.0.5.0/24', '192.168.50.0/24']);
  assert.deepEqual(siteSubnets(nodes, 'tail'), []);
  assert.deepEqual([...tailnetGroup(nodes)].sort(), ['phone', 'ts']);
});

test('stateCounts sorts devices by state', () => {
  const st = { router: { state: 'online' }, nas: { state: 'down' }, pc: { state: 'unknown', reason: 'away_from_site' } };
  assert.deepEqual(stateCounts(nodes.slice(0, 5), st), { total: 5, online: 1, down: 1, unknown: 1, absent: 0, untracked: 2 });
});

test('siteSummary: internet speed, provider, ports, last check', () => {
  const st = {
    router: { state: 'online', updated: 100, link: { measured: { down_mbit: 309, up_mbit: 228 } } },
    nas: { state: 'online', updated: 130 },
    pc: { state: 'unknown', reason: 'away_from_site', updated: 120 },
  };
  const s = siteSummary('home', nodes, st, ['Internet']);
  assert.deepEqual(s.internet, { id: 'net', isp: null, down: 309, up: 228, capacity: 500 });
  assert.deepEqual(s.ports, { used: 4, total: 12 }); // router: NAS + switch; switch: uplink + PC
  assert.equal(s.lastCheck, 130);
  assert.equal(s.away, true);
  assert.equal(s.tailnet, false);
  const c = siteSummary('cottage', nodes, {}, ['Internet']);
  assert.equal(c.internet.isp, 'LTE - Example Mobile');
  assert.equal(c.internet.capacity, null);
  assert.equal(c.ports, null);
  const plan = nodes.map((n) => (n.id === 'net' ? { ...n, name: 'Optika', meta: 'O2 · 1Gbit' } : n));
  assert.equal(siteSummary('home', plan, {}, ['Internet']).internet.capacity, null);
  assert.equal(siteSummary('home', plan, {}, ['Internet']).internet.isp, 'Optika · O2 · 1Gbit');
  const t = siteSummary('tail', nodes, {});
  assert.equal(t.tailnet, true);
  assert.equal(t.internet, null);
  assert.deepEqual(t.subnets, []);
});

test('matchNode searches name, addresses and MAC', () => {
  const pc = nodes[4];
  assert.ok(matchNode(pc, 'pc'));
  assert.ok(matchNode(pc, '192.168.0.2'));
  assert.ok(matchNode(pc, 'AA:BB'));
  assert.ok(matchNode(nodes[9], '100.70.30'));
  assert.ok(!matchNode(pc, 'nas'));
  assert.ok(matchNode(pc, ''));
});

test('siteReach: Tailscale, away, then the best subnet reach', async () => {
  const { siteReach } = await import('../src/lib/sites.js');
  const base = { tailnet: false, away: false, subnets: ['10.0.5.0/24', '192.168.50.0/24'] };
  assert.equal(siteReach({ ...base, tailnet: true }), 'tailnet');
  assert.equal(siteReach({ ...base, away: true }, { '10.0.5.0/24': 'local' }), 'away');
  assert.equal(siteReach(base, { '10.0.5.0/24': 'unreachable', '192.168.50.0/24': 'routed' }), 'routed');
  assert.equal(siteReach(base, { '10.0.5.0/24': 'local' }), 'local');
  assert.equal(siteReach(base, {}), null);
});
