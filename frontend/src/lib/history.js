// Pure helpers for the node history sparkline (GET /api/history/{id}).
// A point is {t, up, down, unknown, lat, lat_max}: one bucket of `bucket_s` seconds
// starting at `t`; buckets without samples are missing from the list.

export const RANGES = ['24h', '7d', '30d'];

/** State of one bucket: online, down (nothing but down), mixed (some down) or unknown. */
export function bucketState(p) {
  if (p.down > 0) return p.up > 0 ? 'mixed' : 'down';
  if (p.up > 0) return 'online';
  return 'unknown';
}

const r1 = (v) => Math.round(v * 10) / 10;

/**
 * Geometry of the sparkline: a latency line (`path`, SVG path data, broken at gaps
 * and at buckets without latency) over the time axis, and a state strip (`bars`).
 * The y axis runs from 0 to `maxLat` (the highest bucket average).
 */
export function sparkline(history, { width = 290, height = 44 } = {}) {
  const { start, end, bucket_s: bucket, points = [] } = history || {};
  if (!points.length || !(end > start)) return { path: '', bars: [], maxLat: null, dots: [] };
  const sx = width / (end - start);
  const x = (t) => r1((t - start) * sx);
  const lats = points.map((p) => p.lat).filter((v) => v != null);
  const maxLat = lats.length ? Math.max(...lats) : null;
  const y = (v) => r1(height - (maxLat ? (v / maxLat) * (height - 2) : 0) - 1);
  const segments = [];
  let prev = null;
  for (const p of points) {
    if (p.lat == null) {
      prev = null;
      continue;
    }
    if (!prev || p.t - prev.t !== bucket) segments.push([]);
    segments.at(-1).push({ x: x(p.t + bucket / 2), y: y(p.lat) });
    prev = p;
  }
  const path = segments.map((seg) => seg.map((q, i) => `${i ? 'L' : 'M'}${q.x} ${q.y}`).join('')).join('');
  const dots = segments.filter((seg) => seg.length === 1).map((seg) => seg[0]); // a lone point draws no line
  const bars = points.map((p) => ({ x: x(p.t), w: Math.max(r1(bucket * sx), 1), state: bucketState(p), t: p.t }));
  return { path, bars, maxLat, dots };
}

/** The point under horizontal position `px` of a `width` wide chart, or null. */
export function pointAt(history, px, width) {
  const { start, end, bucket_s: bucket, points = [] } = history || {};
  if (!points.length || !(end > start)) return null;
  const t = start + (px / width) * (end - start);
  const b = Math.floor((t - start) / bucket) * bucket + start;
  return points.find((p) => p.t === b) || null;
}

/** "99.95 %" style availability, "–" when unknown. */
export function formatPct(v, locale = 'en-GB') {
  if (v == null) return '–';
  return `${new Intl.NumberFormat(locale, { maximumFractionDigits: v >= 99 && v < 100 ? 2 : 1 }).format(v)} %`;
}
