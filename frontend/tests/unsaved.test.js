import test from 'node:test';
import assert from 'node:assert/strict';
import { countChanges, describeChanges, fingerprint, issueTarget } from '../src/lib/unsaved.js';
import { withDefaults } from '../src/lib/alerts.js';

const base = () => ({ version: 2, title: 'Home', language: 'en', refresh_seconds: 30,
  sites: [{ id: 'home', name: 'Home' }],
  nodes: [{ id: 'net', type: 'internet', name: 'Internet', site: 'home' },
    { id: 'router', type: 'router', name: 'Router', parent: 'net', link: { kind: 'internet' }, address: '192.168.1.1', monitor: { type: 'ping' } }],
  links: [] });
// what Settings does to a loaded config
const draftOf = (c) => ({ ...structuredClone(c), links: c.links || [], alerts: withDefaults(c.alerts) });

test('countChanges: an untouched draft has nothing to save', () => {
  assert.equal(countChanges(base(), draftOf(base())), 0);
  assert.equal(countChanges(null, null), 0);
});

test('countChanges: each device and location counts once, however much of it changed', () => {
  const d = draftOf(base());
  d.nodes[1].name = 'Gateway';
  d.nodes[1].address = '192.168.1.254';
  assert.equal(countChanges(base(), d), 1);
  d.nodes.push({ id: 'nas', type: 'nas', name: 'NAS', parent: 'router', link: { kind: 'cable' } });
  assert.equal(countChanges(base(), d), 2);
  d.nodes.shift(); // a removed device
  assert.equal(countChanges(base(), d), 3);
  d.sites[0].name = 'Flat';
  assert.equal(countChanges(base(), d), 4);
});

test('countChanges: general values, links and alert rules', () => {
  const d = draftOf(base());
  d.title = 'Our network';
  d.refresh_seconds = 60;
  assert.equal(countChanges(base(), d), 2);
  d.links.push({ a: 'net', b: 'router', kind: 'tailscale', label: '' });
  assert.equal(countChanges(base(), d), 3);
  d.alerts.channels = ['ntfy'];
  d.alerts.failures = 5;
  assert.equal(countChanges(base(), d), 4);
});

test('countChanges: an empty link label is the same as none', () => {
  const c = { ...base(), links: [{ a: 'net', b: 'router', kind: 'tailscale' }] };
  const d = draftOf(c);
  d.links[0].label = '';
  assert.equal(countChanges(c, d), 0);
});

test('issueTarget: a path into nodes names the device and the field', () => {
  const c = base();
  assert.deepEqual(issueTarget('nodes.1.monitor.url', c), { id: 'router', name: 'Router', field: 'monitor.url', labelKey: 'drawer.monitor' });
  assert.deepEqual(issueTarget('nodes.0', c), { id: 'net', name: 'Internet', field: '', labelKey: '' });
  assert.equal(issueTarget('nodes.9.name', c), null);
  assert.equal(issueTarget('sites.0.name', c), null);
  assert.equal(issueTarget('', c), null);
});

test('countChanges: the version check counts once, and a config without the key means on', () => {
  const d = draftOf(base());
  d.update_check = true; // the checkbox ticked on a config that never had the key
  assert.equal(countChanges(base(), d), 0);
  d.update_check = false;
  assert.equal(countChanges(base(), d), 1);
});

test('fingerprint: the order of keys does not matter, the content does', () => {
  assert.equal(fingerprint({ a: 1, b: { c: 2, d: [1, 2] } }), fingerprint({ b: { d: [1, 2], c: 2 }, a: 1 }));
  assert.notEqual(fingerprint({ a: [1, 2] }), fingerprint({ a: [2, 1] }));
});

test('countChanges: a device stored again with its keys in another order is no change', () => {
  const d = draftOf(base());
  const r = d.nodes[1];
  d.nodes[1] = { monitor: r.monitor, address: r.address, link: r.link, parent: r.parent, name: r.name, type: r.type, id: r.id };
  assert.equal(countChanges(base(), d), 0);
});

test('describeChanges: a changed device lists its fields, short values with before and after', () => {
  const d = draftOf(base());
  d.nodes[1].name = 'Gateway';
  d.nodes[1].type = 'switch';
  d.nodes[1].monitor = { type: 'http', url: 'http://192.168.1.1' };
  delete d.nodes[1].address;
  const [c] = describeChanges(base(), d);
  assert.deepEqual([c.what, c.op, c.id, c.name], ['node', 'changed', 'router', 'Gateway']);
  const f = Object.fromEntries(c.fields.map((x) => [x.key, x]));
  assert.deepEqual(Object.keys(f).sort(), ['address', 'monitor', 'name', 'type']);
  assert.deepEqual([f.name.from, f.name.to, f.name.labelKey], ['Router', 'Gateway', 'common.name']);
  assert.deepEqual([f.address.from, f.address.to], ['192.168.1.1', '']);
  assert.equal(f.type.tr, 'node_type.');
  assert.equal(f.monitor.from, undefined); // a whole check does not fit on a line
  assert.equal(f.monitor.labelKey, 'drawer.monitor');
});

test('describeChanges: a parent and a location are shown by name; added and removed items', () => {
  const b = base();
  b.nodes.push({ id: 'sw', type: 'switch', name: 'Switch', parent: 'router', link: { kind: 'cable' } },
    { id: 'pc', type: 'pc', name: 'PC', parent: 'router', link: { kind: 'cable' } });
  const d = draftOf(b);
  d.nodes[3].parent = 'sw';
  d.nodes.splice(0, 1);
  d.nodes.push({ id: 'nas', type: 'nas', name: 'NAS', parent: 'sw', link: { kind: 'cable' } });
  d.sites.push({ id: 'cabin', name: 'Cabin' });
  const list = describeChanges(b, d);
  const pc = list.find((c) => c.id === 'pc');
  assert.deepEqual([pc.fields[0].key, pc.fields[0].from, pc.fields[0].to], ['parent', 'Router', 'Switch']);
  assert.deepEqual(list.filter((c) => c.op !== 'changed').map((c) => [c.what, c.op, c.name]),
    [['node', 'added', 'NAS'], ['node', 'removed', 'Internet'], ['site', 'added', 'Cabin']]);
});

test('describeChanges: general values, links and alerts; one item for each count', () => {
  const d = draftOf(base());
  d.title = 'Our network';
  d.update_check = false;
  d.links.push({ a: 'net', b: 'router', kind: 'tailscale', label: '' });
  d.alerts.channels = ['ntfy'];
  const list = describeChanges(base(), d);
  assert.equal(list.length, countChanges(base(), d));
  assert.deepEqual(list.map((c) => c.key || c.what), ['links', 'title', 'update_check', 'alerts']);
  assert.deepEqual([list[1].from, list[1].to, list[1].labelKey], ['Home', 'Our network', 'wizard.welcome.name']);
  assert.deepEqual(describeChanges(base(), draftOf(base())), []);
});

test('describeChanges: defaults spelled out in the saved config are not changes', () => {
  const b = base();
  Object.assign(b.nodes[1], { hub: false, snmp: false, dhcp: false, iperf3: false, fields: {}, meta: null, always_on: null });
  b.nodes[1].link.mesh = false;
  b.nodes[1].ports = { lan: 4, wan: 0 };
  const d = draftOf(base());
  d.nodes[1].ports = { lan: 4 };
  assert.deepEqual(describeChanges(b, d), []);
  d.nodes[1].hub = true;
  assert.deepEqual(describeChanges(b, d)[0].fields.map((f) => f.key), ['hub']);
  d.nodes[1].hub = false;
  d.nodes[1].always_on = false; // three states: off is not the same as unset
  assert.deepEqual(describeChanges(b, d)[0].fields.map((f) => f.key), ['always_on']);
});
