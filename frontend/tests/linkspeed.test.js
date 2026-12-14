import { test } from 'node:test';
import assert from 'node:assert/strict';
import { ago, flowMbit, formatMbit, linkLabel, linkParts, withLinkLabels } from '../src/lib/linkspeed.js';
import { flowSeconds } from '../src/lib/flow.js';
import { mbit, uploadSize } from '../src/lib/speedtest.js';

const t = (key, p) => ({ 'link.measured': `naměřeno ${p?.value}`, 'link.estimate': `≈ ${p?.value}` })[key];

test('formatMbit', () => {
  assert.equal(formatMbit(940), '940 Mbit');
  assert.equal(formatMbit(1000), '1 Gbit');
  assert.equal(formatMbit(2500), '2.5 Gbit');
  assert.equal(formatMbit(866.7), '867 Mbit');
  assert.equal(formatMbit(8.38), '8.4 Mbit');
  assert.equal(formatMbit(0.85), '850 kbit');
  assert.equal(formatMbit(null), '');
  assert.equal(formatMbit(0), '');
});

test('manual label wins; measured is appended', () => {
  const link = { negotiated: { mbit: 816, source: 'host_wifi' }, measured: { down_mbit: 940, up_mbit: 900 } };
  assert.equal(linkLabel({ label: '1 Gbit' }, link, t), '1 Gbit · naměřeno 940 Mbit');
  assert.deepEqual(linkParts({ label: '1 Gbit' }, link).capacity, { mbit: 1000, source: 'manual' });
});

test('automatic capacity fills a label without a speed', () => {
  const link = { negotiated: { mbit: 816, source: 'host_wifi' } };
  assert.equal(linkLabel({ label: '5 GHz' }, link, t), '5 GHz · 816 Mbit');
  assert.equal(linkLabel({ label: null }, link, t), '816 Mbit');
});

test('the ping estimate only shows when nothing else says anything', () => {
  const est = { estimate: { mbit: 90 } };
  assert.equal(linkLabel({ label: '5 GHz' }, est, t), '5 GHz · ≈ 90 Mbit');
  assert.equal(linkLabel({ label: '100 Mbit' }, est, t), '100 Mbit');
  assert.equal(linkLabel({}, { ...est, negotiated: { mbit: 300, source: 'host_wifi' } }, t), '300 Mbit');
  assert.equal(linkLabel({}, { ...est, measured: { down_mbit: 50 } }, t), 'naměřeno 50 Mbit');
  assert.equal(linkLabel({}, { estimate: { mbit: null, reason: 'estimate_too_fast' } }, t), '');
});

test('flow speed follows the resolved capacity', () => {
  assert.equal(flowMbit({ label: '100 Mbit' }, { negotiated: { mbit: 1000 } }), 100);
  assert.equal(flowMbit({ label: '5 GHz' }, { negotiated: { mbit: 816 } }), 816);
  assert.equal(flowMbit({}, { estimate: { mbit: 40 } }), 40);
  // edge.speed drives the animation even when the label has no unit
  assert.ok(flowSeconds({ kind: 'wifi', label: '5 GHz', speed: 1000 }) < flowSeconds({ kind: 'wifi', label: '5 GHz' }));
});

test('withLinkLabels touches only tree links with values', () => {
  const edges = [{ a: 'r', b: 'pc', label: '5 GHz' }, { a: 'x', b: 'y', label: 'extra' }, { a: 'r', b: 'tv', label: '1 Gbit' }];
  const status = { pc: { link: { negotiated: { mbit: 816 } } }, y: { link: { negotiated: { mbit: 5 } } } };
  const out = withLinkLabels(edges, status, (e) => e.a === 'r', t);
  assert.equal(out[0].label, '5 GHz · 816 Mbit');
  assert.equal(out[0].manualLabel, '5 GHz');
  assert.equal(out[1], edges[1]);
  assert.equal(out[2], edges[2]);
});

test('ago is relative and localised', () => {
  const now = Date.UTC(2026, 0, 1, 12, 0, 0);
  assert.match(ago(now / 1000 - 180, 'en-GB', now), /3 minutes ago/);
  assert.equal(ago(null, 'en-GB', now), '');
});

test('speed test helpers', () => {
  assert.equal(mbit(12_500_000, 1), 100);
  assert.equal(mbit(1, 0), null);
  assert.equal(uploadSize(100, 3, 2e6, 300e6), 37_500_000);
  assert.equal(uploadSize(null, 3, 2e6, 300e6), 2e6);
  assert.equal(uploadSize(10_000, 3, 2e6, 298e6), 298e6);
});

test('flow follows real traffic where counters exist', () => {
  const busy = flowSeconds({ kind: 'cable', label: '1 Gbit', traffic: 900 });
  const quiet = flowSeconds({ kind: 'cable', label: '1 Gbit', traffic: 0.5 });
  const idle = flowSeconds({ kind: 'cable', label: '1 Gbit', traffic: 0 });
  assert.ok(busy < quiet && quiet < idle, `${busy} < ${quiet} < ${idle}`);
  assert.equal(idle, 3.2);
  assert.equal(flowSeconds({ kind: 'cable', traffic: 5000 }), 0.35);
  const out = withLinkLabels([{ a: 'r', b: 'pc' }], { pc: { link: { traffic: { rx_mbit: 40, tx_mbit: 3 } } } }, () => true, t);
  assert.equal(out[0].traffic, 40);
});
