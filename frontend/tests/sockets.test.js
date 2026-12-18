import { test } from 'node:test';
import assert from 'node:assert/strict';
import { cleanPorts, cleanSocket, pinOf, portPlan, portPlans, socketChoices, socketEnds, socketOf, socketRows } from '../src/lib/sockets.js';

// the user's real network: Archer AX10 (4 LAN + WAN) and HP 1410 16G (16 ports)
const home = [
  { id: 'net', type: 'internet', site: 'doma' },
  { id: 'archer', type: 'router', parent: 'net', link: { kind: 'internet' }, ports: { lan: 4, wan: 1 } },
  { id: 'tv', type: 'tv', parent: 'archer', link: { label: '100Mbit' } },
  { id: 'nas', type: 'nas', parent: 'archer', link: {} },
  { id: 'study-pc', type: 'desktop', parent: 'archer', link: { kind: 'wifi' } },
  { id: 'appletv', type: 'streamer', parent: 'archer' },
  { id: 'vacuum', type: 'other', parent: 'archer', link: { kind: 'wifi' } },
  { id: 'o2', type: 'internet', site: 'chalupa' },
  { id: 'ne200', type: 'modem5g', parent: 'o2', link: { kind: 'internet' } },
  { id: 'hp', type: 'switch', parent: 'ne200', link: { label: '1 Gbit' }, ports: { lan: 16 } },
  { id: 'ha', type: 'pi', parent: 'hp' },
  { id: 'tapo', type: 'hub', parent: 'hp' },
  { id: 'phone', type: 'phone', parent: 'hp', link: { kind: 'tailscale' } },
];

test('router: uplink in WAN, cable children fill LAN in order, Wi-Fi to the antenna', () => {
  const p = portPlan(home[1], home);
  assert.deepEqual(p.wan, [{ n: 1, id: 'net', up: true }]);
  assert.deepEqual(p.lan.map((s) => s.id), ['tv', 'nas', 'appletv', null]);
  assert.equal(p.used, 3);
  assert.equal(p.free, 1);
  assert.equal(p.total, 4);
  assert.deepEqual(p.wifi, ['study-pc', 'vacuum']);
  assert.deepEqual(p.over, []);
  assert.equal(p.up, 'wan');
});

test('switch: the uplink takes port 1, Tailscale children take none', () => {
  const p = portPlan(home.find((n) => n.id === 'hp'), home);
  assert.deepEqual(p.lan.slice(0, 4), [
    { n: 1, id: 'ne200', up: true, pinned: false }, { n: 2, id: 'ha', up: false, pinned: false },
    { n: 3, id: 'tapo', up: false, pinned: false }, { n: 4, id: null, up: false, pinned: false }]);
  assert.equal(p.used, 3);
  assert.equal(p.free, 13);
  assert.equal(p.up, 'lan');
  assert.deepEqual(p.wan, []);
});

test('more cable children than ports: the rest overflow', () => {
  const nodes = [{ id: 's', type: 'switch', ports: { lan: 2 }, site: 'x' },
    ...['a', 'b', 'c'].map((id) => ({ id, parent: 's' }))];
  const p = portPlan(nodes[0], nodes);
  assert.deepEqual(p.lan.map((s) => s.id), ['a', 'b']);
  assert.deepEqual(p.over, ['c']);
  assert.equal(p.free, 0);
});

test('no port count, wrong type or a Wi-Fi uplink', () => {
  assert.equal(portPlan({ id: 'r', type: 'router' }, []), null);
  assert.equal(portPlan({ id: 'n', type: 'nas', ports: { lan: 2 } }, []), null);
  assert.equal(portPlan({ id: 'r', type: 'router', ports: { lan: 0 } }, []), null);
  const mesh = portPlan({ id: 'ap', type: 'ap', parent: 'r', link: { kind: 'wifi' }, ports: { lan: 1 } }, []);
  assert.equal(mesh.up, null);
  assert.equal(mesh.used, 0);
  // a WAN count on a switch is ignored; a router without WAN uses LAN 1 for its uplink
  assert.deepEqual(portPlan({ id: 's', type: 'switch', parent: 'r', ports: { lan: 4, wan: 1 } }, []).wan, []);
  assert.equal(portPlan({ id: 'r2', type: 'router', parent: 'r', ports: { lan: 4 } }, []).up, 'lan');
});

test('portPlans and socketEnds: where each line ends', () => {
  const plans = portPlans(Object.fromEntries(home.map((n) => [n.id, n])));
  assert.deepEqual(Object.keys(plans).sort(), ['archer', 'hp']);
  assert.deepEqual(socketEnds(plans, 'net', 'archer'), { a: null, b: 'wan-1' });
  assert.deepEqual(socketEnds(plans, 'archer', 'nas'), { a: 'lan-2', b: null });
  assert.deepEqual(socketEnds(plans, 'archer', 'vacuum'), { a: 'wifi', b: null });
  assert.deepEqual(socketEnds(plans, 'ne200', 'hp'), { a: null, b: 'lan-1' });
  assert.deepEqual(socketEnds(plans, 'hp', 'tapo'), { a: 'lan-3', b: null });
  assert.deepEqual(socketEnds(plans, 'hp', 'phone'), { a: null, b: null });
  assert.deepEqual(socketEnds(plans, 'x', 'y'), { a: null, b: null });
});

test('socketRows splits long rows evenly', () => {
  assert.deepEqual(socketRows(0), []);
  assert.deepEqual(socketRows(4), [[0, 4]]);
  assert.deepEqual(socketRows(8), [[0, 8]]);
  assert.deepEqual(socketRows(15), [[0, 8], [8, 15]]);
  assert.deepEqual(socketRows(24), [[0, 8], [8, 16], [16, 24]]);
  assert.deepEqual(socketRows(20, 16), [[0, 10], [10, 20]]);
});

test('cleanPorts: form values to config', () => {
  assert.deepEqual(cleanPorts('router', '4', '1'), { lan: 4, wan: 1 });
  assert.deepEqual(cleanPorts('router', 4, ''), { lan: 4 });
  assert.deepEqual(cleanPorts('switch', '16', '1'), { lan: 16 });
  assert.deepEqual(cleanPorts('switch', 99, 0), { lan: 52 });
  assert.equal(cleanPorts('switch', '', ''), undefined);
  assert.equal(cleanPorts('switch', '0', ''), undefined);
  assert.equal(cleanPorts('nas', '4', ''), undefined);
});

// ---------------------------------------------------------------- pinned sockets (link.socket)
const pin = (list, pins) => list.map((n) => (n.id in pins ? { ...n, link: { ...n.link, socket: pins[n.id] } } : n));

test('pinned children take their sockets, the rest fill the free ones in order', () => {
  const nodes = pin(home, { ha: 5, tapo: 12, appletv: 4 });
  const hp = portPlan(nodes.find((n) => n.id === 'hp'), nodes);
  assert.equal(socketOf(hp, 'ha'), 5);
  assert.equal(socketOf(hp, 'tapo'), 12);
  assert.deepEqual(hp.lan[0], { n: 1, id: 'ne200', up: true, pinned: false });
  assert.equal(hp.lan[4].pinned, true);
  assert.equal(hp.used, 3);
  const archer = portPlan(nodes[1], nodes);
  // Apple TV on LAN 4; tv and nas keep filling from LAN 1
  assert.deepEqual(archer.lan.map((s) => s.id), ['tv', 'nas', null, 'appletv']);
  assert.deepEqual(socketEnds({ archer }, 'archer', 'appletv'), { a: 'lan-4', b: null });
  const plans = portPlans(nodes);
  assert.deepEqual(socketEnds(plans, 'hp', 'tapo'), { a: 'lan-12', b: null });
});

test('a child pinned to port 1 of a switch moves the uplink to the lowest free socket', () => {
  const nodes = pin(home, { tapo: 1 });
  const hp = portPlan(nodes.find((n) => n.id === 'hp'), nodes);
  assert.deepEqual(hp.lan.slice(0, 4).map((s) => [s.id, s.up]),
    [['tapo', false], ['ne200', true], ['ha', false], [null, false]]);
  assert.deepEqual(socketEnds(portPlans(nodes), 'ne200', 'hp'), { a: null, b: 'lan-2' });
});

test('invalid pins fall back to automatic; overflow still works', () => {
  const nodes = [{ id: 's', type: 'switch', ports: { lan: 2 }, site: 'x' },
    { id: 'a', parent: 's', link: { socket: 2 } }, { id: 'b', parent: 's', link: { socket: 2 } },
    { id: 'c', parent: 's', link: { socket: 9 } }, { id: 'w', parent: 's', link: { kind: 'wifi', socket: 1 } }];
  const p = portPlan(nodes[0], nodes);
  assert.deepEqual(p.lan.map((s) => s.id), ['b', 'a']);
  assert.deepEqual(p.over, ['c']);
  assert.deepEqual(p.wifi, ['w']);
  assert.equal(pinOf(nodes[4]), null);
});

test('socket choices: ports not pinned by another child, the current pin included', () => {
  const nodes = pin(home, { ha: 5, tapo: 12 });
  const hp = nodes.find((n) => n.id === 'hp');
  const forTapo = socketChoices(hp, nodes, 'tapo');
  assert.equal(forTapo.length, 15);
  assert.ok(!forTapo.some((c) => c.n === 5));
  assert.ok(forTapo.some((c) => c.n === 12));
  // the uplink and unpinned children show where they are now
  assert.deepEqual(forTapo[0], { n: 1, by: 'ne200' });
  assert.deepEqual(socketChoices(home[0], home, 'x'), []);
});

test('cleanSocket: a number on a cable, else automatic', () => {
  assert.equal(cleanSocket('cable', '5'), 5);
  assert.equal(cleanSocket(undefined, 3), 3);
  assert.equal(cleanSocket('cable', ''), undefined);
  assert.equal(cleanSocket('wifi', '5'), undefined);
  assert.equal(cleanSocket('cable', '0'), undefined);
});
