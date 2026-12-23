import { test } from 'node:test';
import assert from 'node:assert/strict';
import { cleanMonitor, cleanNode, descendants, isDownState, newMonitor, siteOf } from '../src/lib/editing.js';

test('cleanMonitor drops empty values and converts numbers', () => {
  assert.deepEqual(cleanMonitor({ type: 'ping', target: '', port: '443', timeout: '2' }), { type: 'ping', port: 443, timeout: 2 });
  assert.deepEqual(cleanMonitor({ type: 'home_assistant', entity: 'sensor.x', down_states: 'off, unavailable' }),
    { type: 'home_assistant', entity: 'sensor.x', down_states: ['off', 'unavailable'] });
  assert.equal(cleanMonitor(null), undefined);
  assert.equal(cleanMonitor({ type: '' }), undefined);
  assert.equal(newMonitor('none'), null);
});

test('Home Assistant down states: the default is shown and matched like the backend', () => {
  const m = newMonitor('home_assistant');
  assert.equal(m.down_states, 'unavailable, unknown, off, none');
  assert.deepEqual(cleanMonitor({ ...m, entity: 'siren.hub' }).down_states, ['unavailable', 'unknown', 'off', 'none']);
  assert.equal(isDownState('off', m.down_states), true);          // a quiet siren would count as down
  assert.equal(isDownState('off', 'unavailable, unknown'), false); // ... until "off" is removed
  assert.equal(isDownState('Unavailable', 'unavailable'), true);
  assert.equal(isDownState(null, 'none'), true);
});

test('cleanNode for root and child nodes', () => {
  assert.deepEqual(cleanNode({ id: 'net', type: 'internet', name: ' Internet ', site: 'home', parent: '', link: { kind: 'cable' } }),
    { id: 'net', type: 'internet', name: 'Internet', site: 'home' });
  assert.deepEqual(
    cleanNode({ id: 'nas', type: 'nas', name: 'NAS', parent: 'r', site: '', link: { kind: 'wifi', label: ' ' },
      address: '10.0.0.2', meta: '', hub: false, fieldRows: [['Model', 'X'], ['', 'ignored']],
      monitor: { type: 'ping', target: '', port: '', timeout: 2 } }),
    { id: 'nas', type: 'nas', name: 'NAS', parent: 'r', link: { kind: 'wifi' }, address: '10.0.0.2',
      fields: { Model: 'X' }, monitor: { type: 'ping', timeout: 2 } });
});

test('descendants and siteOf', () => {
  const nodes = [{ id: 'a', site: 's' }, { id: 'b', parent: 'a' }, { id: 'c', parent: 'b' }, { id: 'd', site: 't' }];
  assert.deepEqual([...descendants(nodes, 'a')].sort(), ['a', 'b', 'c']);
  assert.equal(siteOf(nodes, 'c'), 's');
  assert.equal(siteOf(nodes, 'd'), 't');
});

import { applyFormSite, defaultParent, formSite } from '../src/lib/editing.js';

const NODES = [
  { id: 'net', type: 'internet', site: 'home' },
  { id: 'r', type: 'router', parent: 'net' },
  { id: 'nas', type: 'nas', parent: 'r' },
  { id: 'net2', type: 'internet', site: 'cottage' },
  { id: 'cross', type: 'pi', parent: 'r', site: 'cottage' },
];

test('formSite: explicit site wins, otherwise inherited', () => {
  assert.equal(formSite(NODES, NODES[2]), 'home');
  assert.equal(formSite(NODES, NODES[4]), 'cottage');
  assert.equal(formSite(NODES, { parent: '', site: '' }), '');
});

test('applyFormSite: child in the same location inherits, others keep a site', () => {
  assert.equal(applyFormSite(NODES, { parent: 'r', loc: 'home' }).site, '');
  assert.equal(applyFormSite(NODES, { parent: 'r', loc: 'cottage' }).site, 'cottage');
  assert.equal(applyFormSite(NODES, { parent: '', loc: 'cottage' }).site, 'cottage');
});

test('defaultParent prefers the router of the location', () => {
  assert.equal(defaultParent(NODES, 'home'), 'r');
  assert.equal(defaultParent(NODES, 'cottage'), 'net2');
  assert.equal(defaultParent(NODES, 'empty'), '');
});

test('cleanNode drops a ping / tailscale check when there is nothing to check', () => {
  assert.equal(cleanNode({ id: 'a', name: 'A', site: 's', monitor: { type: 'ping', target: '', port: '' } }).monitor, undefined);
  assert.equal(cleanNode({ id: 'a', name: 'A', site: 's', monitor: { type: 'tailscale', target: '' } }).monitor, undefined);
  assert.deepEqual(cleanNode({ id: 'a', name: 'A', site: 's', address: '10.0.0.1', monitor: { type: 'ping' } }).monitor, { type: 'ping' });
  assert.deepEqual(cleanNode({ id: 'a', name: 'A', site: 's', monitor: { type: 'ping', target: 'nas.local' } }).monitor,
    { type: 'ping', target: 'nas.local' });
  assert.deepEqual(cleanNode({ id: 'a', name: 'A', site: 's', monitor: { type: 'truenas' } }).monitor, { type: 'truenas' });
});

test('defaultParent takes a 5G modem when there is no router', () => {
  const nodes = [{ id: 'net', type: 'internet', site: 'c' }, { id: 'm', type: 'modem5g', parent: 'net' }, { id: 'sw', type: 'switch', parent: 'm', hub: true }];
  assert.equal(defaultParent(nodes, 'c'), 'm');
});

import { monitorProblem } from '../src/lib/editing.js';

test('monitorProblem: HA needs an entity, HTTP a URL', () => {
  assert.equal(monitorProblem(null), null);
  assert.equal(monitorProblem({ type: 'home_assistant', entity: ' ' }), 'settings.entity_required');
  assert.equal(monitorProblem({ type: 'home_assistant', entity: 'binary_sensor.x' }), null);
  assert.equal(monitorProblem({ type: 'http', url: 'http://' }), 'settings.url_required');
  assert.equal(monitorProblem({ type: 'http', url: 'https://nas.local:8443/x' }), null);
  assert.equal(monitorProblem({ type: 'ping' }), null);
});

test('cleanNode keeps the switch port and SNMP / iperf3 only with an address', async () => {
  const { cleanNode } = await import('../src/lib/editing.js');
  const n = cleanNode({ id: 'pc', name: 'PC', parent: 'sw', link: { kind: 'cable', label: '', port: ' Gi1/0/5 ' },
    snmp: true, iperf3: true, address: '10.0.0.5' });
  assert.deepEqual(n.link, { kind: 'cable', port: 'Gi1/0/5' });
  assert.ok(n.snmp && n.iperf3);
  const bare = cleanNode({ id: 'x', name: 'X', parent: 'sw', link: { kind: 'cable', port: '' }, snmp: true });
  assert.ok(!('port' in bare.link) && !bare.snmp);
});

test('removeSite drops the location, its devices and their links', async () => {
  const { removeSite } = await import('../src/lib/editing.js');
  const cfg = {
    sites: [{ id: 'home', name: 'Home' }, { id: 'test', name: 'TEST' }],
    nodes: [
      { id: 'h-net', type: 'internet', site: 'home' },
      { id: 'h-r', type: 'router', parent: 'h-net' },
      { id: 't-net', type: 'internet', site: 'test' },
      { id: 't-r', type: 'router', parent: 't-net' },
      { id: 't-phone', type: 'phone', parent: 't-r' },
      { id: 'odd', type: 'nas', site: 'home', parent: 't-r' }, // another location, parent in TEST
    ],
    links: [{ a: 'h-r', b: 't-r', kind: 'tailscale' }, { a: 'h-r', b: 'odd', kind: 'cable' }],
  };
  const res = removeSite(cfg, 'test');
  assert.equal(res.nodes, 3);
  assert.equal(res.links, 1);
  assert.deepEqual(res.config.sites.map((s) => s.id), ['home']);
  assert.deepEqual(res.config.nodes.map((n) => n.id), ['h-net', 'h-r', 'odd']);
  assert.equal(res.config.nodes[2].parent, undefined);
  assert.equal(res.config.nodes[2].site, 'home');
  assert.deepEqual(res.config.links, [{ a: 'h-r', b: 'odd', kind: 'cable' }]);
  assert.equal(cfg.nodes.length, 6); // the input is not changed
});

test('cleanNode keeps a port count only where it belongs', () => {
  const base = { id: 'r', name: 'R', site: 'home', parent: '' };
  assert.deepEqual(cleanNode({ ...base, type: 'router', ports: { lan: '4', wan: '1' } }).ports, { lan: 4, wan: 1 });
  assert.deepEqual(cleanNode({ ...base, type: 'switch', ports: { lan: 16, wan: 1 } }).ports, { lan: 16 });
  assert.equal('ports' in cleanNode({ ...base, type: 'nas', ports: { lan: 4 } }), false);
  assert.equal('ports' in cleanNode({ ...base, type: 'router', ports: { lan: '', wan: '' } }), false);
  assert.equal('ports' in cleanNode({ ...base, type: 'router' }), false);
});

test('cleanNode keeps a pinned socket on a cable only', () => {
  const base = { id: 'ha', type: 'pi', name: 'HA', parent: 'hp' };
  assert.deepEqual(cleanNode({ ...base, link: { kind: 'cable', label: '', socket: '5' } }).link, { kind: 'cable', socket: 5 });
  assert.deepEqual(cleanNode({ ...base, link: { kind: 'cable', socket: '' } }).link, { kind: 'cable' });
  assert.deepEqual(cleanNode({ ...base, link: { kind: 'wifi', socket: 5 } }).link, { kind: 'wifi' });
});

test('always on: the default follows the type, only a difference is stored', async () => {
  const { cleanNode, isAlwaysOn } = await import('../src/lib/editing.js');
  const node = (type, always_on) => ({ id: 'x', name: 'X', parent: 'r', type, always_on });
  assert.ok(isAlwaysOn(node('nas')) && !isAlwaysOn(node('other')) && !isAlwaysOn(node('appliance')));
  assert.ok(isAlwaysOn(node('other', true)) && !isAlwaysOn(node('nas', false)));
  assert.ok(!('always_on' in cleanNode(node('nas'))) && !('always_on' in cleanNode(node('nas', true))));
  assert.equal(cleanNode(node('nas', false)).always_on, false);
  assert.equal(cleanNode(node('other', true)).always_on, true);
  assert.ok(!('always_on' in cleanNode(node('tailscale', true))));
});
