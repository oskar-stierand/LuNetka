import { test } from 'node:test';
import assert from 'node:assert/strict';
import { linkLook, meshRoles, pickedLook } from '../src/lib/links.js';
import { cleanNode } from '../src/lib/editing.js';
import { connect } from '../src/lib/wiring.js';
import { buildConfig, newAnswers, newDevice } from '../src/lib/wizard.js';

const net = { id: 'net', type: 'internet', name: 'Internet', site: 's' };
const main = { id: 'main', type: 'router', name: 'Main', parent: 'net', link: { kind: 'internet' } };
const node = (id, parent, kind = 'wifi', type = 'router') => ({ id, type, name: id, parent, link: { kind, mesh: true } });

test('a Wi-Fi backhaul has its own look, a wired one looks like its cable', () => {
  assert.equal(linkLook({ kind: 'wifi', mesh: true }), 'mesh');
  assert.equal(linkLook({ kind: 'cable', mesh: true }), 'cable');
  assert.equal(linkLook({ kind: 'cable', medium: 'fiber', mesh: true }), 'fiber');
  assert.equal(pickedLook({ kind: 'wifi', mesh: true }), 'wifi'); // the form's list has no "mesh"
});

test('the main router is found through switches and other nodes', () => {
  assert.deepEqual(meshRoles([net, main]), {});
  const sw = { id: 'sw', type: 'switch', parent: 'main' };
  assert.deepEqual(meshRoles([net, main, sw, node('n1', 'sw', 'cable'), node('n2', 'n1', 'wifi', 'ap')]),
    { n1: 'node', n2: 'node', main: 'main' });
  assert.deepEqual(meshRoles([node('a', 'b'), node('b', 'a')]), { a: 'node', b: 'node' }); // a loop ends
  assert.deepEqual(meshRoles([node('a')]), { a: 'node' }); // plugged into nothing
});

test('the form keeps the mark only where the backend takes it', () => {
  const clean = (type, link) => cleanNode({ id: 'x', type, name: 'X', parent: 'main', link }).link;
  assert.deepEqual(clean('router', { kind: 'wifi', mesh: true }), { kind: 'wifi', mesh: true });
  assert.deepEqual(clean('router', { kind: 'wifi', mesh: false }), { kind: 'wifi' });
  assert.deepEqual(clean('nas', { kind: 'wifi', mesh: true }), { kind: 'wifi' });
  assert.deepEqual(clean('ap', { kind: 'internet', mesh: true }), { kind: 'internet' });
});

test('wiring: a node stays a node on Wi-Fi and on a cable, not on the internet', () => {
  const other = { id: 'r2', type: 'router', name: 'R2', parent: 'net', link: { kind: 'internet' }, ports: { lan: 4 } };
  const config = { nodes: [net, main, other, node('n', 'main')], links: [] };
  const link = (to) => connect(config, 'n', to).config.nodes.find((n) => n.id === 'n').link;
  assert.deepEqual(link({ parent: 'r2', wifi: true }), { kind: 'wifi', mesh: true });
  assert.deepEqual(link({ parent: 'r2', socket: 2 }), { kind: 'cable', mesh: true, socket: 2 });
  assert.deepEqual(link({ parent: 'net' }), { kind: 'internet' });
});

const labels = { site: 'Home', internet: 'Internet', router: 'Router', switch: 'Switch', ap: 'AP', internetKind: {} };
function wizard(change) {
  const answers = newAnswers();
  change(answers.sites[0]);
  return buildConfig(answers, labels).nodes;
}

test('wizard: the access point as a mesh node', () => {
  const ap = (o) => wizard((s) => { s.switch.enabled = true; Object.assign(s.ap, { enabled: true }, o); }).find((n) => n.type === 'ap');
  const at = (n) => [n.parent, n.link];
  assert.deepEqual(at(ap({})), ['home-switch', { kind: 'cable' }]);
  assert.deepEqual(at(ap({ mesh: true })), ['home-router', { kind: 'wifi', mesh: true }]);
  assert.deepEqual(at(ap({ mesh: true, link: 'cable' })), ['home-switch', { kind: 'cable', mesh: true }]);
});

test('wizard: a second router is a mesh node only when ticked', () => {
  const row = (o) => wizard((s) => { s.devices.push({ ...newDevice(), type: 'router', name: 'Slate', link: 'wifi', ...o }); }).at(-1).link;
  assert.deepEqual(row({}), { kind: 'wifi' });
  assert.deepEqual(row({ mesh: true }), { kind: 'wifi', mesh: true });
  assert.deepEqual(row({ mesh: true, type: 'nas' }), { kind: 'wifi' });
});
