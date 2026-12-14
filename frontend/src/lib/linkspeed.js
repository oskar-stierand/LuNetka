// Link speed on the map: what a line's label says, built from the manual label
// in the config and the automatic values the backend sends in
// status[childId].link (see backend/linkspeed.py). Pure functions, `npm test`.
//
// Precedence: the manual label always wins. Automatic values only fill in what
// it does not say: a negotiated capacity when the label has no speed in it
// ("5 GHz" → "5 GHz · 816 Mbit"), a measured throughput after it
// ("1 Gbit · measured 940 Mbit"), and the ping estimate only when nothing else
// says anything about speed ("≈ 90 Mbit").
import { speedMbit } from './flow.js';

/** "940 Mbit", "1 Gbit", "2.5 Gbit", "8.4 Mbit", "850 kbit" (units are the same in every language). */
export function formatMbit(mbit) {
  if (mbit == null || !Number.isFinite(mbit) || mbit <= 0) return '';
  if (mbit >= 1000) {
    const g = mbit / 1000;
    return `${g >= 10 ? Math.round(g) : Math.round(g * 10) / 10} Gbit`;
  }
  if (mbit < 1) return `${Math.round(mbit * 1000)} kbit`;
  return `${mbit >= 100 ? Math.round(mbit) : Math.round(mbit * 10) / 10} Mbit`;
}

/** The speed values of one link, already resolved by precedence. */
export function linkParts(edge, link) {
  const manual = speedMbit(edge?.label);
  const neg = link?.negotiated?.mbit;
  const m = link?.measured;
  const measured = m ? (m.down_mbit ?? m.up_mbit ?? null) : null;
  const est = link?.estimate?.mbit ?? null;
  return {
    capacity: manual != null ? { mbit: manual, source: 'manual' } : neg ? { mbit: neg, source: link.negotiated.source } : null,
    measured,
    estimate: manual == null && !neg && measured == null ? est : null,
  };
}

/** Text of a line's label; `t` translates ('link.measured', 'link.estimate'). */
export function linkLabel(edge, link, t) {
  const parts = [];
  const manual = edge?.label ? String(edge.label) : '';
  if (manual) parts.push(manual);
  const p = linkParts(edge, link);
  if (p.capacity && p.capacity.source !== 'manual') parts.push(formatMbit(p.capacity.mbit));
  if (p.measured != null) parts.push(t('link.measured', { value: formatMbit(p.measured) }));
  if (p.estimate != null) parts.push(t('link.estimate', { value: formatMbit(p.estimate) }));
  return parts.filter(Boolean).join(' · ');
}

/** Speed for the flow animation: capacity, else measured, else the estimate. */
export function flowMbit(edge, link) {
  const p = linkParts(edge, link);
  return p.capacity?.mbit ?? p.measured ?? link?.estimate?.mbit ?? null;
}

/** Edges for the map with automatic link values merged in. Only tree links
 *  (parent → child) have them; extra links and Tailscale lines keep their label. */
export function withLinkLabels(edges, status, isTree, t) {
  return edges.map((e) => {
    if (!isTree(e)) return e;
    const link = status?.[e.b]?.link;
    if (!link) return e;
    const tr = link.traffic;
    const traffic = tr ? Math.max(tr.rx_mbit || 0, tr.tx_mbit || 0) : null;
    return { ...e, label: linkLabel(e, link, t), manualLabel: e.label ?? null, speed: flowMbit(e, link), traffic };
  });
}

/** "3 min ago" in the current language (Intl, so no translations needed). */
export function ago(at, locale, now = Date.now()) {
  if (!at) return '';
  const s = Math.round((at * 1000 - now) / 1000);
  const rtf = new Intl.RelativeTimeFormat(locale, { numeric: 'auto' });
  const abs = Math.abs(s);
  if (abs < 60) return rtf.format(s, 'second');
  if (abs < 3600) return rtf.format(Math.round(s / 60), 'minute');
  if (abs < 86400) return rtf.format(Math.round(s / 3600), 'hour');
  return rtf.format(Math.round(s / 86400), 'day');
}
