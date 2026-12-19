import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  MAX_K, MIN_K, clampK, clampPan, fitView, fromSaved, isDrag, layoutChanged, layoutSig, parseSaved,
  pinchView, startView, toSaved, wheelFactor, wheelIntent, wheelPan, zoomBy, zoomTo,
} from '../src/lib/zoom.js';

const near = (a, b, eps = 1e-9) => assert.ok(Math.abs(a - b) < eps, `${a} ≉ ${b}`);
// where a map point lands in the viewport
const screen = (v, mx, my) => ({ x: v.x + mx * v.k, y: v.y + my * v.k });

test('zooming around a point keeps that point under the cursor', () => {
  const v0 = { k: 1, x: -120, y: 40 };
  const px = 300, py = 200;
  const mx = (px - v0.x) / v0.k, my = (py - v0.y) / v0.k;
  for (const k of [0.5, 1.7, 2.9]) {
    const v = zoomTo(v0, k, px, py);
    near(screen(v, mx, my).x, px);
    near(screen(v, mx, my).y, py);
  }
  const v = zoomBy({ k: 2, x: 10, y: 10 }, 0.5, 0, 0);
  assert.deepEqual(v, { k: 1, x: 5, y: 5 });
});

test('zoom is clamped between 0.25× and 3×, also around a point', () => {
  assert.equal(clampK(10), MAX_K);
  assert.equal(clampK(0.01), MIN_K);
  assert.equal(clampK(NaN), 1);
  const v = zoomTo({ k: 2, x: 0, y: 0 }, 50, 100, 100);
  assert.equal(v.k, 3);
  near(v.x, 100 - 100 * 1.5); // the point still stays put at the clamped zoom
});

test('fit puts the whole map in the viewport, never above 100 %', () => {
  const big = fitView({ w: 2000, h: 1000 }, { w: 1000, h: 800 });
  assert.equal(big.k, 0.5);
  assert.equal(big.x, 0);
  assert.equal(big.y, 0);
  const tall = fitView({ w: 800, h: 1600 }, { w: 1000, h: 800 });
  assert.equal(tall.k, 0.5);
  assert.equal(tall.x, (1000 - 400) / 2); // centred horizontally
  const small = fitView({ w: 400, h: 300 }, { w: 1000, h: 800 });
  assert.equal(small.k, 1);
  const huge = fitView({ w: 40000, h: 1000 }, { w: 1000, h: 800 });
  assert.equal(huge.k, MIN_K);
  assert.deepEqual(fitView({ w: 0, h: 0 }, { w: 1000, h: 800 }), { k: 1, x: 0, y: 0 });
});

test('start view: fit when larger, 100 % when it fits, 100 % at the top on a phone', () => {
  assert.equal(startView({ w: 2000, h: 1000 }, { w: 1000, h: 800 }).k, 0.5);
  assert.deepEqual(startView({ w: 1000, h: 600 }, { w: 1000, h: 800 }), { k: 1, x: 0, y: 0 });
  assert.deepEqual(startView({ w: 380, h: 3000 }, { w: 380, h: 600 }, true), { k: 1, x: 0, y: 0 });
});

test('pan bounds: a large map cannot be pulled past its edges, a small one stays inside', () => {
  const content = { w: 2000, h: 1000 };
  const port = { w: 1000, h: 800 };
  assert.deepEqual(clampPan({ k: 1, x: 500, y: 300 }, content, port), { k: 1, x: 0, y: 0 });
  assert.deepEqual(clampPan({ k: 1, x: -5000, y: -5000 }, content, port), { k: 1, x: -1000, y: -200 });
  // at 0.25× the map is 500 × 250: it may move, but only inside the viewport
  assert.deepEqual(clampPan({ k: 0.25, x: -100, y: 900 }, content, port), { k: 0.25, x: 0, y: 550 });
  assert.deepEqual(clampPan({ k: 0.25, x: 300, y: 100 }, content, port), { k: 0.25, x: 300, y: 100 });
});

test('pinch zooms by the finger distance around the moving midpoint', () => {
  const start = { k: 1, x: 0, y: 0 };
  const v = pinchView(start, { x: 100, y: 100 }, { x: 200, y: 100 }, { x: 50, y: 100 }, { x: 250, y: 100 });
  assert.equal(v.k, 2);
  near(screen(v, 150, 100).x, 150); // the map point under the midpoint stays there
  const moved = pinchView(start, { x: 100, y: 100 }, { x: 200, y: 100 }, { x: 130, y: 140 }, { x: 230, y: 140 });
  assert.equal(moved.k, 1);
  assert.deepEqual([moved.x, moved.y], [30, 40]); // same distance: a two-finger pan
});

test('a drag is told from a click by a movement threshold', () => {
  assert.equal(isDrag(2, 3), false);
  assert.equal(isDrag(4, 3), true); // 5 px
  assert.equal(isDrag(6, 6, 10), false);
  assert.equal(isDrag(0, 10, 10), true);
});

test('wheel: pinch and mouse wheel zoom, trackpad scroll and shift pan', () => {
  assert.equal(wheelIntent({ ctrlKey: true, deltaY: 3 }), 'zoom');
  assert.equal(wheelIntent({ deltaY: 100, wheelDeltaY: -120 }), 'zoom'); // mouse notch
  assert.equal(wheelIntent({ deltaY: 4, wheelDeltaY: -120 }), 'zoom'); // accelerated mouse on macOS
  assert.equal(wheelIntent({ deltaY: 7, wheelDeltaY: -21 }), 'pan'); // trackpad
  assert.equal(wheelIntent({ deltaY: 0, deltaX: 5 }), 'pan');
  assert.equal(wheelIntent({ deltaY: 3, deltaMode: 1, shiftKey: true }), 'pan');
  assert.equal(wheelIntent({ deltaY: 3, deltaMode: 1 }), 'zoom'); // Firefox, lines
  assert.ok(wheelFactor({ deltaY: 100 }) < 1); // scrolling down zooms out
  assert.ok(wheelFactor({ deltaY: -100 }) > 1);
  near(wheelFactor({ deltaY: 100 }) * wheelFactor({ deltaY: -100 }), 1);
  assert.ok(wheelFactor({ deltaY: 100, ctrlKey: true }) > 0.7); // ctrl + mouse notch: not a leap
  assert.deepEqual(wheelPan({ deltaX: 10, deltaY: -20 }), { dx: -10, dy: 20 });
  assert.deepEqual(wheelPan({ deltaX: 0, deltaY: 3, deltaMode: 1, shiftKey: true }), { dx: -48, dy: 0 });
});

test('a saved view keeps the map point in the middle, whatever the window size', () => {
  const v = { k: 2, x: -300, y: -100 };
  const saved = toSaved(v, { w: 1000, h: 800 }, null);
  const back = fromSaved(saved, { w: 1000, h: 800 });
  near(back.x, v.x); near(back.y, v.y); assert.equal(back.k, 2);
  const wider = fromSaved(saved, { w: 1400, h: 800 });
  near(wider.x, v.x + 200); // the same centre point, 200 px further right
  assert.equal(fromSaved({ k: 99, cx: 0, cy: 0 }, { w: 10, h: 10 }).k, MAX_K);
});

test('re-fit only when the layout changed a lot', () => {
  const a = layoutSig(['home', 'cottage'], 20);
  assert.equal(layoutChanged(a, layoutSig(['cottage', 'home'], 20)), false);
  assert.equal(layoutChanged(a, layoutSig(['cottage', 'home'], 22)), false);
  assert.equal(layoutChanged(a, layoutSig(['cottage', 'home'], 26)), true);
  assert.equal(layoutChanged(a, layoutSig(['cottage', 'home', 'office'], 20)), true);
  assert.equal(layoutChanged(layoutSig(['h'], 2), layoutSig(['h'], 4)), false); // small maps: at least 3
  assert.equal(layoutChanged(null, a), true);
});

test('stored views are validated', () => {
  assert.deepEqual(parseSaved('{"k":1.5,"cx":10,"cy":20,"sig":{"sites":"a","n":3}}'),
    { k: 1.5, cx: 10, cy: 20, sig: { sites: 'a', n: 3 } });
  assert.deepEqual(parseSaved('{"auto":true}'), { auto: true, sig: null });
  assert.equal(parseSaved('{"k":"x"}'), null);
  assert.equal(parseSaved('nope'), null);
  assert.equal(parseSaved(null), null);
});
