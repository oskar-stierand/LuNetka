import { test } from 'node:test';
import assert from 'node:assert/strict';
import { slugify, uniqueId } from '../src/lib/ids.js';
import { buildConfig, newAnswers, newDevice, stepProblems } from '../src/lib/wizard.js';

const labels = {
  network: 'My network', site: 'Home', internet: 'Internet', router: 'Router', switch: 'Switch',
  ap: 'Wi-Fi access point', tailscale: 'Tailscale', internetKind: { fiber: 'Fiber', mobile: 'Mobile (4G/5G)' },
};

test('slugify strips accents and odd characters', () => {
  assert.equal(slugify('Chalupa Zelená'), 'chalupa-zelena');
  assert.equal(slugify('🏠 Domov!'), 'domov');
  assert.equal(slugify('***', 'x'), 'x');
  const taken = new Set(['nas']);
  assert.equal(uniqueId('NAS', taken), 'nas-2');
  assert.equal(uniqueId('NAS', taken), 'nas-3');
});

test('minimal answers give a valid-looking tree', () => {
  const a = newAnswers({ siteName: 'Home' });
  const c = buildConfig(a, labels);
  assert.equal(c.version, 2);
  assert.equal(c.title, 'My network');
  assert.deepEqual(c.sites, [{ id: 'home', name: 'Home' }]);
  assert.deepEqual(c.nodes.map((n) => n.id), ['home-internet', 'home-router']);
  assert.equal(c.nodes[1].parent, 'home-internet');
  assert.equal(c.nodes[1].monitor, undefined); // no address → static
});

test('switch, AP and devices hang off the right parents', () => {
  const a = newAnswers({ siteName: 'Domov' });
  const s = a.sites[0];
  Object.assign(s.internet, { kind: 'mobile', provider: 'O2', speed: '100/30 Mbit' });
  Object.assign(s.router, { name: 'Archer', address: '192.168.0.1' });
  Object.assign(s.switch, { enabled: true, address: '192.168.0.2' });
  s.ap.enabled = true;
  s.devices.push({ ...newDevice('switch'), name: 'NAS', type: 'nas', address: '192.168.0.10' });
  s.devices.push({ ...newDevice('ap'), name: 'Laptop', type: 'laptop' });
  s.devices.push({ ...newDevice('router'), name: '  ' }); // ignored
  const c = buildConfig(a, labels);
  const byId = Object.fromEntries(c.nodes.map((n) => [n.id, n]));
  assert.equal(byId['domov-internet'].meta, 'Mobile (4G/5G) · O2 · 100/30 Mbit');
  assert.deepEqual(byId['domov-router'].link, { kind: 'internet', label: '100/30 Mbit' });
  assert.deepEqual(byId['domov-router'].monitor, { type: 'ping' });
  assert.equal(byId['domov-switch'].parent, 'domov-router');
  assert.equal(byId['domov-ap'].parent, 'domov-switch');
  assert.equal(byId.nas.parent, 'domov-switch');
  assert.equal(byId.laptop.parent, 'domov-ap');
  assert.deepEqual(byId.laptop.link, { kind: 'wifi' });
  assert.equal(c.nodes.length, 6);
});

test('two sites with the same name get distinct ids', () => {
  const a = newAnswers({ siteName: 'Home' });
  a.sites.push({ ...newAnswers({ siteName: 'Home' }).sites[0] });
  const c = buildConfig(a, labels);
  assert.deepEqual(c.sites.map((s) => s.id), ['home', 'home-2']);
  assert.ok(c.nodes.some((n) => n.id === 'home-2-router'));
});

test('tailscale overlay', () => {
  const a = newAnswers({ siteName: 'Home' });
  a.tailscale.enabled = true;
  a.tailscale.devices.push({ name: 'MacBook', type: 'laptop', address: '100.1.2.3' });
  a.tailscale.devices.push({ name: 'No address', type: 'phone', address: '' }); // ignored
  const c = buildConfig(a, labels);
  assert.deepEqual(c.sites[1], { id: 'tailscale', name: 'Tailscale', position: 'bottom' });
  const mac = c.nodes.find((n) => n.id === 'macbook');
  assert.equal(mac.parent, 'tailnet');
  assert.deepEqual(mac.monitor, { type: 'tailscale' });
  assert.equal(c.nodes.length, 4);
});

test('step problems', () => {
  const a = newAnswers();
  assert.deepEqual(stepProblems('sites', a), ['wizard.sites.need_one']);
  a.sites[0].name = 'Home';
  assert.deepEqual(stepProblems('sites', a), []);
  assert.deepEqual(stepProblems('password', a, { password: 'short', confirm: 'short' }), ['wizard.password.too_short']);
  assert.deepEqual(stepProblems('password', a, { password: 'long enough', confirm: 'other' }), ['wizard.password.mismatch']);
  assert.deepEqual(stepProblems('password', a, { password: 'long enough', confirm: 'long enough' }), []);
});
