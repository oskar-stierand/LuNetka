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

import { placeLabel } from '../src/lib/flow.js';

test('placeLabel keeps a free spot and slides off cards and other labels', () => {
  const seg = { x1: 0, y1: 0, x2: 0, y2: 200 };
  const size = { w: 40, h: 16 };
  assert.deepEqual(placeLabel(seg, { lx: 0, ly: 100 }, size, []), { lx: 0, ly: 100 });
  // a label already at y=100 → moves along the line, still on x=0, no overlap
  const taken = [{ l: -23, r: 23, t: 89, b: 111 }];
  const p = placeLabel(seg, { lx: 0, ly: 100 }, size, taken);
  assert.equal(p.lx, 0);
  assert.ok(Math.abs(p.ly - 100) >= 22, `moved to ${p.ly}`);
  // short line in a narrow gap: shifts sideways next to the other label
  const gap = [{ l: -200, r: 200, t: -10, b: 88 }, { l: -200, r: 200, t: 112, b: 300 }, { l: -23, r: 23, t: 92, b: 108 }];
  const side = placeLabel(seg, { lx: 0, ly: 100 }, size, gap);
  assert.equal(side.ly, 100);
  assert.ok(Math.abs(side.lx) >= 46, `shifted to ${side.lx}`);
  // nothing free at all → keeps the preferred point
  assert.deepEqual(placeLabel(seg, { lx: 0, ly: 100 }, size, [{ l: -500, r: 500, t: -10, b: 210 }]), { lx: 0, ly: 100 });
});

import { arcOffsets } from '../src/lib/flow.js';

test('arcOffsets: middle lowered, outer lifted, symmetric', () => {
  const parent = { cx: 500, cy: 0 };
  const kids = [100, 300, 500, 700, 900].map((cx) => ({ cx, cy: 130, w: 180 }));
  const off = arcOffsets(parent, kids);
  assert.ok(off[2] > 0, 'middle goes down');
  assert.ok(off[0] < 0, 'outer goes up');
  assert.equal(off[0], off[4]);
  assert.equal(off[1], off[3]);
  assert.ok(off[0] < off[1] && off[1] < off[2]);
  assert.ok(130 + off[0] > 0, 'never above the parent');
  // narrow row: no extra depth, middle stays
  const narrow = [400, 500, 600].map((cx) => ({ cx, cy: 130, w: 90 }));
  assert.equal(arcOffsets(parent, narrow)[1], 0);
  assert.deepEqual(arcOffsets(parent, kids.slice(0, 2)), [0, 0]);
});

test('edgeAnchors: bottom edge to top edge, else side to side', async () => {
  const { edgeAnchors } = await import('../src/lib/flow.js');
  const parent = { cx: 100, cy: 50, w: 176, h: 60 };
  const child = { cx: 300, cy: 200, w: 176, h: 80 };
  assert.deepEqual(edgeAnchors(parent, child),
    { a: { side: 'bottom', cx: 100, cy: 80 }, b: { side: 'top', cx: 300, cy: 160 } });
  assert.deepEqual(edgeAnchors(child, parent),
    { a: { side: 'top', cx: 300, cy: 160 }, b: { side: 'bottom', cx: 100, cy: 80 } });
  // lifted beside the parent (the arc): sides facing each other
  const beside = { cx: 320, cy: 90, w: 176, h: 60 };
  assert.deepEqual(edgeAnchors(parent, beside),
    { a: { side: 'right', cx: 188, cy: 50 }, b: { side: 'left', cx: 232, cy: 90 } });
  assert.deepEqual(edgeAnchors(beside, parent).a.side, 'left');
});
