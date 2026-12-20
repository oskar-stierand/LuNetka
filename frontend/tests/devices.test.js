import { test } from 'node:test';
import assert from 'node:assert/strict';
import { deviceGroups, linkedNode, nodeLink, queue, readRange, writeRange, RANGE_KEY } from '../src/lib/devices.js';

const nodes = [
  { id: 'inet', type: 'internet', name: 'Internet', site: 'home' },
  { id: 'router', type: 'router', name: 'Router', parent: 'inet', monitor: { type: 'ping' }, address: '192.168.1.1' },
  { id: 'sw', type: 'switch', name: 'Switch', parent: 'router' },
  { id: 'nas', type: 'nas', name: 'NAS', parent: 'sw', monitor: { type: 'truenas' } },
  { id: 'cab-r', type: 'router', name: 'Cabin router', site: 'cabin', monitor: { type: 'ping' } },
  { id: 'lost', type: 'pi', name: 'Pi', site: 'gone', monitor: { type: 'ping' } },
  { id: 'loose', type: 'other', name: 'Loose' },
];
const sites = [{ id: 'cabin', name: 'Cabin' }, { id: 'home', name: 'Home' }];

test('deviceGroups: locations in config order, the map tree inside, network elements apart', () => {
  const g = deviceGroups(nodes, sites);
  assert.deepEqual(g.map((x) => x.id), ['cabin', 'home', null]);
  const home = g[1];
  assert.equal(home.name, 'Home');
  assert.deepEqual(home.rows.map((n) => n.id), ['router', 'nas']);
  assert.deepEqual(home.quiet.map((n) => n.id), ['inet', 'sw']);
});

test('deviceGroups: no location or an unknown one goes to "other"', () => {
  const other = deviceGroups(nodes, sites).at(-1);
  assert.equal(other.name, null);
  assert.deepEqual(other.rows.map((n) => n.id), ['lost']);
  assert.deepEqual(other.quiet.map((n) => n.id), ['loose']);
});

test('deviceGroups: the search filters and drops empty locations', () => {
  const g = deviceGroups(nodes, sites, '192.168');
  assert.deepEqual(g.map((x) => x.id), ['home']);
  assert.deepEqual(g[0].rows.map((n) => n.id), ['router']);
  assert.deepEqual(g[0].quiet, []);
  assert.deepEqual(deviceGroups(nodes, sites, 'nothing like it'), []);
  assert.deepEqual(deviceGroups([], []), []);
});

test('nodeLink and linkedNode round-trip, other hashes are not a device', () => {
  assert.equal(nodeLink('nas'), '#/?node=nas');
  for (const id of ['nas', 'a b', 'x/y?z&w=1', 'čaj']) assert.equal(linkedNode(nodeLink(id)), id);
  for (const h of ['#/', '', null, '#/devices', '#/?other=1', '#/settings?node=x', '#/?node=']) assert.equal(linkedNode(h), null);
});

test('the range is remembered, anything unknown is 24h', () => {
  const store = new Map();
  const storage = { getItem: (k) => store.get(k) ?? null, setItem: (k, v) => store.set(k, v) };
  assert.equal(readRange(storage), '24h');
  writeRange(storage, '30d');
  assert.equal(store.get(RANGE_KEY), '30d');
  assert.equal(readRange(storage), '30d');
  writeRange(storage, '1y');
  assert.equal(readRange(storage), '30d');
  store.set(RANGE_KEY, 'junk');
  assert.equal(readRange(storage), '24h');
  assert.equal(readRange(null), '24h');
  assert.equal(readRange({ getItem: () => { throw new Error('private'); } }), '24h');
});

test('queue runs at most `limit` tasks at once, in order, and passes results and errors on', async () => {
  const q = queue(2);
  let running = 0;
  let peak = 0;
  const order = [];
  const task = (i, fail = false) => async () => {
    running++;
    peak = Math.max(peak, running);
    order.push(i);
    await new Promise((r) => setTimeout(r, 5));
    running--;
    if (fail) throw new Error(`no ${i}`);
    return i * 10;
  };
  const results = await Promise.allSettled([0, 1, 2, 3, 4].map((i) => q.run(task(i, i === 3))));
  assert.equal(peak, 2);
  assert.deepEqual(order, [0, 1, 2, 3, 4]);
  assert.deepEqual(results.map((r) => r.status), ['fulfilled', 'fulfilled', 'fulfilled', 'rejected', 'fulfilled']);
  assert.equal(results[4].value, 40);
  assert.equal(q.active, 0);
  assert.equal(q.waiting, 0);
});
