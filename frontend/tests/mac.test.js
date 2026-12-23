import { test } from 'node:test';
import assert from 'node:assert/strict';
import { cleanMacInput, formatMac, isPrivateMac, macRow, normalizeMac } from '../src/lib/mac.js';
import { lanNodes } from '../src/lib/discover.js';
import { cleanNode } from '../src/lib/editing.js';

test('normalizeMac accepts the common spellings', () => {
  for (const raw of ['AA:BB:CC:DD:EE:FF', 'aa-bb-cc-dd-ee-ff', 'aabb.ccdd.eeff', 'AABBCCDDEEFF', ' aa:bb:cc:dd:ee:ff ']) {
    assert.equal(normalizeMac(raw), 'aa:bb:cc:dd:ee:ff');
  }
  for (const raw of ['', null, 'aa:bb:cc', 'zz:bb:cc:dd:ee:ff', 'aa:bb:cc:dd:ee:ff:00']) assert.equal(normalizeMac(raw), null);
});

test('formatMac shows upper case with colons', () => {
  assert.equal(formatMac('24:5a:4c:1e:20:01'), '24:5A:4C:1E:20:01');
  assert.equal(formatMac('nope'), '');
});

test('isPrivateMac: the locally administered bit', () => {
  assert.equal(isPrivateMac('0a:11:22:33:44:55'), true);
  assert.equal(isPrivateMac('24:5a:4c:1e:20:01'), false);
});

test('macRow: status first, the config before the first poll, nothing when unknown', () => {
  const node = { id: 'r', mac: '24:5a:4c:1e:20:01' };
  assert.deepEqual(macRow(node, { mac: { mac: '24:5a:4c:1e:20:01', vendor: 'Ubiquiti', private: false } }),
    { mac: '24:5A:4C:1E:20:01', vendor: 'Ubiquiti', private: false });
  assert.deepEqual(macRow(node, null), { mac: '24:5A:4C:1E:20:01', vendor: null, private: false });
  assert.deepEqual(macRow({ id: 'p' }, { mac: { mac: '0a:11:22:33:44:55', vendor: null, private: true } }),
    { mac: '0A:11:22:33:44:55', vendor: null, private: true });
  assert.equal(macRow({ id: 'x' }, { state: 'online' }), null);
});

test('cleanMacInput: empty, stored form, or invalid', () => {
  assert.equal(cleanMacInput(''), '');
  assert.equal(cleanMacInput('AA-BB-CC-DD-EE-FF'), 'aa:bb:cc:dd:ee:ff');
  assert.equal(cleanMacInput('xyz'), null);
});

test('cleanNode keeps a valid MAC in the stored form', () => {
  assert.equal(cleanNode({ id: 'a', name: 'A', site: 's', mac: 'AA-BB-CC-DD-EE-FF' }).mac, 'aa:bb:cc:dd:ee:ff');
  assert.equal(cleanNode({ id: 'a', name: 'A', site: 's', mac: '' }).mac, undefined);
});

test('devices added from the search keep their MAC, also a random one', () => {
  const [a, b] = lanNodes([
    { ip: '192.168.1.5', name: 'A', type: 'nas', mac: 'aa:bb:cc:dd:ee:ff', private_mac: false },
    { ip: '192.168.1.6', name: 'B', type: 'phone', mac: '0a:11:22:33:44:55', private_mac: true },
  ], 'router', []);
  assert.equal(a.mac, 'aa:bb:cc:dd:ee:ff');
  assert.equal(b.mac, '0a:11:22:33:44:55'); // DHCP: it is recognized by it
});
