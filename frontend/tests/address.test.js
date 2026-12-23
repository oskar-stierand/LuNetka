import test from 'node:test';
import assert from 'node:assert/strict';
import { addressNow, offerOf, pendingOffer, withAddress } from '../src/lib/address.js';
import { lanNodes, mapNode, movedDevices, onTheMap, reviewRows } from '../src/lib/discover.js';
import { cleanNode, isDynamicIp } from '../src/lib/editing.js';
import { groupOf } from '../src/lib/netlog.js';

const status = { nas: { address: { offer: { address: '192.168.1.77' } } }, phone: { address: { current: '192.168.1.145', configured: '192.168.1.131' } } };

test('only the offer that still waits can be answered from the log', () => {
  const e = { kind: 'address_found', node: 'nas', params: { to: '192.168.1.77' } };
  assert.equal(pendingOffer(e, status), '192.168.1.77');
  assert.equal(pendingOffer({ ...e, params: { to: '192.168.1.50' } }, status), null);
  assert.equal(pendingOffer({ ...e, kind: 'address_followed' }, status), null);
  assert.equal(pendingOffer(e, {}), null);
  assert.equal(offerOf(status.phone), null);
  assert.equal(groupOf('address_found'), 'state');
  assert.equal(groupOf('address_updated'), 'config');
});

test('a followed device shows where it is and what the config says', () => {
  assert.deepEqual(addressNow({ address: '192.168.1.131' }, status.phone), { address: '192.168.1.145', configured: '192.168.1.131' });
  assert.deepEqual(addressNow({ address: '192.168.1.10' }, status.nas), { address: '192.168.1.10', configured: null });
  assert.deepEqual(addressNow(null, null), { address: '', configured: null });
});

test('a new address also changes the check, but not a check of something else', () => {
  const at = (monitor) => withAddress({ address: '192.168.1.10', monitor }, '192.168.1.77').monitor;
  assert.equal(at({ type: 'http', url: 'http://192.168.1.10:5000/a' }).url, 'http://192.168.1.77:5000/a');
  assert.equal(at({ type: 'http', url: 'https://example.com/192.168.1.10' }).url, 'https://example.com/192.168.1.10');
  assert.equal(at({ type: 'ping', target: '192.168.1.10' }).target, '192.168.1.77');
  assert.equal(at({ type: 'ping', target: 'nas.lan' }).target, 'nas.lan');
  assert.equal(withAddress({ address: 'a' }, 'b').address, 'b');
});

test('the switch: by type, stored only when it differs', () => {
  assert.ok(isDynamicIp({ type: 'phone' }) && !isDynamicIp({ type: 'nas' }) && isDynamicIp({ type: 'nas', dynamic_ip: true }));
  const node = (type, dynamic_ip) => cleanNode({ id: 'x', name: 'X', parent: 'r', type, dynamic_ip });
  assert.ok(!('dynamic_ip' in node('phone', true)));
  assert.equal(node('phone', false).dynamic_ip, false);
  assert.equal(node('nas', true).dynamic_ip, true);
});

test('the search recognizes a device by its MAC, not by who has its address now', () => {
  const nodes = [{ id: 'nas', name: 'NAS', address: '192.168.1.10', mac: 'aa:00:00:00:00:01' }];
  const results = [{ ip: '192.168.1.77', mac: 'aa:00:00:00:00:01', node: 'nas', node_moved: true },
    { ip: '192.168.1.10', mac: 'aa:00:00:00:00:02' }];
  assert.equal(mapNode(results[0], nodes, results).id, 'nas');
  assert.equal(mapNode(results[1], nodes, results), null);
  assert.equal(mapNode(results[1], nodes).id, 'nas'); // nothing says the NAS is elsewhere
  assert.equal(mapNode({ ...results[1], not_node: ['nas'] }, nodes), null);
  assert.deepEqual(reviewRows(results, { nodes }).map((r) => r.known), [true, false]);
  assert.deepEqual(movedDevices(results, nodes), [{ id: 'nas', name: 'NAS', from: '192.168.1.10', to: '192.168.1.77' }]);
  assert.deepEqual(movedDevices(results, [{ ...nodes[0], address: '192.168.1.77' }]), []); // updated in the draft
  assert.ok(onTheMap({ ip: '1.1.1.1' }, { known: new Set(['1.1.1.1']) })); // the wizard has no nodes
});

test('a random MAC is kept too: the device is recognized by it', () => {
  assert.equal(lanNodes([{ ip: '192.168.1.5', mac: '0a:11:22:33:44:55', private_mac: true, type: 'phone' }], 'r', [])[0].mac, '0a:11:22:33:44:55');
});
