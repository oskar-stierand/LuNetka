// The weekly summary (backend/weekly.py) and repeated outages (backend/outages.py):
// pure helpers for the summary panel and the device drawer. The backend sends codes,
// ids and numbers; these turn them into texts in the UI language. Tested with `npm test`.
import { formatPct } from './history.js';
import { duration } from './netlog.js';

/** "Mon 15 Dec – Sun 21 Dec" for a summary's [start, end) (end is exclusive). */
export function rangeLabel(start, end, locale = 'en') {
  if (start == null || end == null) return '';
  const opts = { weekday: 'short', day: 'numeric', month: 'short' };
  const fmt = new Intl.DateTimeFormat(locale, opts);
  const a = new Date(start * 1000);
  const b = new Date((end - 1) * 1000);
  return typeof fmt.formatRange === 'function' ? fmt.formatRange(a, b) : `${fmt.format(a)} – ${fmt.format(b)}`;
}

/** The change against the week before: {dir: 'better' | 'worse' | 'same' | null, key}.
 *  `higherIsBetter`: availability yes, outages no. Small changes count as the same. */
export function trend(now, prev, { higherIsBetter = true, epsilon = 0 } = {}) {
  if (now == null || prev == null) return { dir: null };
  const d = now - prev;
  if (Math.abs(d) <= epsilon) return { dir: 'same' };
  return { dir: (d > 0) === higherIsBetter ? 'better' : 'worse' };
}

/** Availability as text, '–' without data. */
export const pct = (v, locale) => formatPct(v, locale);

/** Clock time "03:02" of a finding's local hour / minute. */
export function clockTime(hour, minute) {
  if (hour == null) return '';
  return `${String(hour).padStart(2, '0')}:${String(minute ?? 0).padStart(2, '0')}`;
}

/** Durations in words, '' for nothing. */
export const dur = (s, locale) => (s ? duration(s, locale) : '');

/** Tiles at the top of a summary: [{key, value, prev, trend}] (codes → the panel translates). */
export function tiles(facts, locale = 'en') {
  const t = facts?.totals || {};
  return [
    { key: 'availability', value: pct(t.availability, locale), prev: pct(t.prev_availability, locale),
      trend: trend(t.availability, t.prev_availability, { epsilon: 0.01 }) },
    { key: 'outages', value: String(t.outages ?? 0), prev: String(t.prev_outages ?? 0),
      trend: trend(t.outages, t.prev_outages, { higherIsBetter: false }) },
    { key: 'downtime', value: dur(t.down_s, locale) || '0', prev: dur(t.prev_down_s, locale) || '0',
      trend: trend(t.down_s, t.prev_down_s, { higherIsBetter: false, epsilon: 59 }) },
    { key: 'changes', value: String(t.config_changes ?? 0), prev: null, trend: { dir: null } },
  ];
}

/** Is there anything to list in a section of the facts? */
export function sections(facts) {
  const f = facts || {};
  return {
    repeated: !!f.repeated?.length,
    sites: (f.sites || []).length > 1,
    most: !!f.most_outages?.length,
    reboots: !!f.reboots?.length,
    devices: !!(f.added?.length || f.removed?.length),
    ports: !!(f.ports_opened?.length || f.ports_closed?.length),
    latency: !!f.latency?.length,
  };
}

/** The text under a summary's AI part: why there is no text (an assistant_* code),
 *  or who wrote it and what it cost. Returns {kind, ...}. */
export function aiNote(summary) {
  if (!summary) return { kind: 'none' };
  if (summary.text?.demo) return { kind: 'demo' };
  if (summary.text) return { kind: 'written', cost: summary.text.usage?.cost_usd ?? null };
  const reason = summary.ai_error?.reason || 'assistant_off';
  return { kind: reason === 'assistant_off' ? 'off' : 'error', reason, params: summary.ai_error?.params || {} };
}

/** Devices of a repeated-outages report that a down entry in the change log should mark:
 *  {id: outages}, only for entries of the last `days`. */
export function repeatOf(entry, repeats, now, days = 7) {
  if (!entry || entry.kind !== 'down' || !entry.node || !repeats) return null;
  const n = repeats[entry.node];
  return n && now - entry.ts <= days * 86400 ? n : null;
}
