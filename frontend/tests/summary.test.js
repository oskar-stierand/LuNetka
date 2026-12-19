import { test } from 'node:test';
import assert from 'node:assert/strict';
import { aiNote, clockTime, rangeLabel, repeatOf, sections, tiles, trend } from '../src/lib/summary.js';

test('trend: better / worse / same, depending on which way is good', () => {
  assert.deepEqual(trend(99.9, 99.5), { dir: 'better' });
  assert.deepEqual(trend(3, 5, { higherIsBetter: false }), { dir: 'better' });
  assert.deepEqual(trend(5, 3, { higherIsBetter: false }), { dir: 'worse' });
  assert.deepEqual(trend(99.5, 99.505, { epsilon: 0.01 }), { dir: 'same' });
  assert.deepEqual(trend(1, null), { dir: null });
});

test('tiles from the totals, with the week before', () => {
  const t = tiles({ totals: { availability: 99.2, prev_availability: 98, outages: 4, prev_outages: 9,
    down_s: 3600, prev_down_s: 7200, config_changes: 2 } });
  assert.deepEqual(t.map((x) => x.key), ['availability', 'outages', 'downtime', 'changes']);
  assert.equal(t[0].trend.dir, 'better');
  assert.equal(t[1].value, '4');
  assert.equal(t[1].trend.dir, 'better');
  assert.equal(t[2].value, '1 hour');
  assert.equal(t[3].prev, null);
  assert.equal(tiles({})[2].value, '0');
});

test('sections: only those with something to list', () => {
  const s = sections({ repeated: [{}], sites: [{}], latency: [], added: [{}] });
  assert.equal(s.repeated, true);
  assert.equal(s.sites, false); // one site: nothing to compare
  assert.equal(s.devices, true);
  assert.equal(s.latency, false);
  assert.equal(sections(null).most, false);
});

test('AI note: demo, written with cost, off, or an error code', () => {
  assert.deepEqual(aiNote(null), { kind: 'none' });
  assert.deepEqual(aiNote({ text: { demo: true } }), { kind: 'demo' });
  assert.deepEqual(aiNote({ text: { md: 'x', usage: { cost_usd: 0.0004 } } }), { kind: 'written', cost: 0.0004 });
  assert.equal(aiNote({ ai_error: { reason: 'assistant_off' } }).kind, 'off');
  assert.deepEqual(aiNote({ ai_error: { reason: 'assistant_auth', params: {} } }),
    { kind: 'error', reason: 'assistant_auth', params: {} });
  assert.equal(aiNote({}).kind, 'off');
});

test('clock time and range label', () => {
  assert.equal(clockTime(3, 2), '03:02');
  assert.equal(clockTime(null), '');
  const start = Date.UTC(2026, 11, 14) / 1000;
  assert.ok(rangeLabel(start, start + 7 * 86400, 'en').length > 5);
  assert.equal(rangeLabel(null, 1), '');
});

test('repeat badge: only down entries of devices in the report, in the last 7 days', () => {
  const now = 10 * 86400;
  const repeats = { cam: 5 };
  assert.equal(repeatOf({ kind: 'down', node: 'cam', ts: now - 3600 }, repeats, now), 5);
  assert.equal(repeatOf({ kind: 'down', node: 'cam', ts: now - 8 * 86400 }, repeats, now), null);
  assert.equal(repeatOf({ kind: 'up', node: 'cam', ts: now }, repeats, now), null);
  assert.equal(repeatOf({ kind: 'down', node: 'pc', ts: now }, repeats, now), null);
  assert.equal(repeatOf({ kind: 'down', node: 'cam', ts: now }, null, now), null);
});
