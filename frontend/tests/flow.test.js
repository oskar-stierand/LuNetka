import { test } from 'node:test';
import assert from 'node:assert/strict';
import { flowSeconds, isActive, labelPoint, speedMbit } from '../src/lib/flow.js';

test('speedMbit reads link labels', () => {
  assert.equal(speedMbit('1Gbit'), 1000);
  assert.equal(speedMbit('1 Gbitt'), 1000);
  assert.equal(speedMbit('100Mbit'), 100);
  assert.equal(speedMbit('2,5 Gb/s'), 2500);
  assert.equal(speedMbit('5g'), null); // Wi-Fi band, not a speed
  assert.equal(speedMbit('100.70.20.2'), null);
  assert.equal(speedMbit(undefined), null);
});

test('flowSeconds: gigabit faster than Wi-Fi faster than 100 Mbit', () => {
  const g = flowSeconds({ kind: 'cable', label: '1Gbit' });
  const w = flowSeconds({ kind: 'wifi', label: '5g' });
  const m = flowSeconds({ kind: 'cable', label: '100Mbit' });
  assert.ok(g < w && w < m, `${g} < ${w} < ${m}`);
  assert.equal(flowSeconds({ kind: 'cable', label: '10Gbit' }), 0.35);
});

test('isActive needs both ends up; VPN lines follow the VPN state', () => {
  const status = { r: { state: 'online' }, net: { state: 'static' }, tv: { state: 'down' },
    ha: { state: 'online', tailscale: { state: 'online' } }, nas: { state: 'online', tailscale: { state: 'down' } },
    tailnet: { state: 'static' } };
  assert.ok(isActive({ a: 'net', b: 'r' }, status));
  assert.ok(!isActive({ a: 'r', b: 'tv' }, status));
  assert.ok(!isActive({ a: 'r', b: 'nope' }, status));
  assert.ok(isActive({ a: 'tailnet', b: 'ha', vpn: true }, status));
  assert.ok(!isActive({ a: 'tailnet', b: 'nas', vpn: true }, status));
});

test('labelPoint sits in the gap between the cards', () => {
  // router above, child below: cards 190×80, centres 140 px apart vertically
  const p = { cx: 100, cy: 0, w: 190, h: 50 };
  const q = { cx: 100, cy: 140, w: 190, h: 120 };
  const { lx, ly } = labelPoint(p, q);
  assert.equal(lx, 100);
  assert.equal(ly, (25 + 80) / 2); // between bottom of p (25) and top of q (80)
  // slanted line: middle of the row gap, on the line
  const r = labelPoint({ cx: 0, cy: 0, w: 100, h: 40 }, { cx: 400, cy: 100, w: 100, h: 60 });
  assert.equal(r.ly, (20 + 70) / 2);
  assert.equal(r.lx, 180);
  // side by side: middle of the visible part
  assert.deepEqual(labelPoint({ cx: 0, cy: 0, w: 100, h: 40 }, { cx: 300, cy: 0, w: 100, h: 40 }), { lx: 150, ly: 0 });
  // overlapping cards fall back to the midpoint
  assert.deepEqual(labelPoint({ cx: 0, cy: 0, w: 100, h: 100 }, { cx: 10, cy: 0, w: 100, h: 100 }), { lx: 5, ly: 0 });
});
