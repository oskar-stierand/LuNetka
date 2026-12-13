import { test } from 'node:test';
import assert from 'node:assert/strict';
import { bucketState, formatPct, pointAt, sparkline } from '../src/lib/history.js';

const pt = (t, up, down, lat, unknown = 0) => ({ t, up, down, unknown, lat, lat_max: lat });

test('bucketState', () => {
  assert.equal(bucketState(pt(0, 3, 0, 1)), 'online');
  assert.equal(bucketState(pt(0, 0, 2, null)), 'down');
  assert.equal(bucketState(pt(0, 1, 1, 1)), 'mixed');
  assert.equal(bucketState(pt(0, 0, 0, null, 4)), 'unknown');
});

test('sparkline scales time and latency, breaks the line at gaps', () => {
  const h = { start: 0, end: 100, bucket_s: 10, points: [pt(0, 1, 0, 10), pt(10, 1, 0, 20), pt(40, 1, 0, 5), pt(50, 0, 1, null), pt(60, 1, 0, 10)] };
  const s = sparkline(h, { width: 100, height: 22 });
  assert.equal(s.maxLat, 20);
  // y: 22 - v/20*20 - 1 → 10 ms = 11, 20 ms = 1, 5 ms = 16
  assert.equal(s.path, 'M5 11L15 1M45 16M65 11');
  assert.deepEqual(s.dots, [{ x: 45, y: 16 }, { x: 65, y: 11 }]);
  assert.deepEqual(s.bars.map((b) => [b.x, b.w, b.state]), [
    [0, 10, 'online'], [10, 10, 'online'], [40, 10, 'online'], [50, 10, 'down'], [60, 10, 'online'],
  ]);
});

test('sparkline without data', () => {
  assert.deepEqual(sparkline({ start: 0, end: 10, bucket_s: 1, points: [] }), { path: '', bars: [], maxLat: null, dots: [] });
  assert.equal(sparkline(null).path, '');
});

test('sparkline with only down samples has bars but no line', () => {
  const s = sparkline({ start: 0, end: 20, bucket_s: 10, points: [pt(0, 0, 1, null)] }, { width: 20 });
  assert.equal(s.path, '');
  assert.equal(s.maxLat, null);
  assert.equal(s.bars[0].state, 'down');
});

test('pointAt finds the bucket under the pointer', () => {
  const h = { start: 100, end: 200, bucket_s: 10, points: [pt(150, 1, 0, 3)] };
  assert.equal(pointAt(h, 55, 100).t, 150);
  assert.equal(pointAt(h, 59.9, 100).t, 150);
  assert.equal(pointAt(h, 61, 100), null);
});

test('formatPct', () => {
  assert.equal(formatPct(null), '–');
  assert.equal(formatPct(100), '100 %');
  assert.equal(formatPct(99.954), '99.95 %');
  assert.equal(formatPct(87.66), '87.7 %');
  assert.equal(formatPct(99.5, 'cs-CZ'), '99,5 %');
});
