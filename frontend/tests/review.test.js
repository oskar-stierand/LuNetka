import { test } from 'node:test';
import assert from 'node:assert/strict';
import { findingDevices, findingKey, findingParams, groupFindings, severityCounts } from '../src/lib/review.js';

const f = (code, severity, nodes, params = {}) => ({ code, severity, nodes, params });

test('findings are grouped most severe first, empty groups dropped', () => {
  const list = [f('unmonitored', 'info', ['a']), f('frequent_outages', 'problem', ['b']), f('site_away', 'info', ['c'])];
  const g = groupFindings(list);
  assert.deepEqual(g.map((x) => x.severity), ['problem', 'info']);
  assert.deepEqual(g[1].items.map((x) => x.code), ['unmonitored', 'site_away']);
  assert.deepEqual(groupFindings([]), []);
  assert.deepEqual(severityCounts(list), { problem: 1, warning: 0, info: 2 });
});

test('finding key: Wi-Fi device with devices behind it gets the longer text', () => {
  assert.equal(findingKey(f('wifi_stationary', 'info', ['pc'], { type: 'desktop', count: 0 })), 'review.code.wifi_stationary');
  assert.equal(findingKey(f('wifi_stationary', 'warning', ['nas', 'cam'], { type: 'nas', count: 1 })),
    'review.code.wifi_stationary_parent');
  assert.equal(findingKey(f('port_overflow', 'warning', ['sw'])), 'review.code.port_overflow');
});

test('finding params: names by id, speeds, types, sites', () => {
  const names = { sw: 'Switch', r: 'Router', nas: 'NAS' };
  const ctx = { nameOf: (id) => names[id] || id, siteName: (id) => ({ cot: 'Cottage' })[id] || id, t: (k) => `T(${k})` };
  assert.deepEqual(findingParams(f('slow_link_parent', 'warning', ['sw', 'r'], { mbit: 100, expected_mbit: 1000, source: 'snmp' }), ctx),
    { mbit: 100, expected_mbit: 1000, source: 'snmp', name: 'Switch', speed: '100 Mbit', expected: '1 Gbit', parent: 'Router' });
  assert.equal(findingParams(f('wifi_stationary', 'info', ['nas'], { type: 'nas', count: 0 }), ctx).type, 'T(node_type.nas)');
  assert.equal(findingParams(f('site_away', 'warning', ['x'], { site: 'cot', count: 1 }), ctx).site, 'Cottage');
  const pattern = findingParams(f('outage_time_pattern', 'warning', ['r'], { hour: 3, minute: 2, on_days: 5, days: 7, outages: 5 }), ctx);
  assert.equal(pattern.time, '03:02');
  assert.equal(pattern.name, 'Router');
  assert.equal(findingParams(f('repeated_outages', 'warning', ['nas'], { outages: 4, down_s: 600, longest_s: 300 }), ctx).down, '10 minutes');
  assert.equal(findingParams(f('outages_common_parent', 'warning', ['sw', 'nas', 'r'], { times: 2, days: 7 }), ctx).devices_list, 'NAS, Router');
  assert.equal(findingParams(f('frequent_outages', 'problem', ['nas'], { availability: 85.2, flaps: 6, days: 7 }), ctx).availability, '85.2');
  assert.equal(findingParams(f('flapping', 'warning', ['nas'], { availability: 99.4, flaps: 6, days: 7 }),
    { ...ctx, num: (n) => n.toLocaleString('cs') }).availability, '99,4');
  assert.equal(findingParams(f('unmonitored', 'info', []), ctx).name, '');
});

test('low availability says how long and names the switch', () => {
  const p = findingParams(f('frequent_outages', 'warning', ['w'], { availability: 95.7, flaps: 12, down_s: 26000, days: 7 }),
    { nameOf: () => 'Pračka', t: (k) => `T(${k})`, locale: 'cs' });
  assert.equal(p.down, '7 hodin');
  assert.equal(p.always_on, 'T(settings.always_on)');
});

test('devices listed once each', () => {
  assert.deepEqual(findingDevices(f('port_overflow', 'warning', ['sw', 'c', 'c'])), ['sw', 'c']);
  assert.deepEqual(findingDevices({ code: 'x' }), []);
});
