// Link geometry and the "data flow" animation of map lines. Pure functions,
// tested with `npm test`.

/** Link speed in Mbit/s from its label ("1Gbit", "100 Mbit", "1 Gbitt"), or null.
 *  Needs a "bit"/"bps" unit, so a Wi-Fi band label like "5g" is not 5 Gbit. */
export function speedMbit(label) {
  const m = String(label || '').match(/(\d+(?:[.,]\d+)?)\s*([kmg])\s*(?:bit|b\/s|bps)/i);
  if (!m) return null;
  const n = parseFloat(m[1].replace(',', '.'));
  return n * { k: 0.001, m: 1, g: 1000 }[m[2].toLowerCase()];
}

/** Seconds for one dash period of the flow: faster links flow faster.
 *  Gigabit ~0.45 s, Wi-Fi (no speed given) in the middle, 100 Mbit ~1.3 s. */
export function flowSeconds(edge) {
  const mbit = speedMbit(edge.label);
  if (mbit != null) {
    // log scale: 1000 → 0.45, 100 → 1.3, 10 → 2.15; clamped
    const s = 1.3 - 0.85 * Math.log10(mbit / 100);
    return Math.round(Math.min(2.4, Math.max(0.35, s)) * 100) / 100;
  }
  return { wifi: 0.8, tailscale: 1.0, internet: 0.6 }[edge.kind] ?? 0.9;
}

const UP = new Set(['online', 'static']);

/** Is data flowing on this line? Both ends must be up; a Tailscale overlay line
 *  follows the device's VPN state. */
export function isActive(edge, status) {
  const st = (id) => status?.[id]?.state;
  if (edge.vpn) return status?.[edge.b]?.tailscale?.state === 'online' && UP.has(st(edge.a) || 'static');
  return UP.has(st(edge.a)) && UP.has(st(edge.b));
}

/**
 * Where to put a line's label, not on the edge of a card (the midpoint of the
 * card centres lands right at the top of a card in the next row). Boxes:
 * {cx, cy, w, h}.
 */
export function labelPoint(p, q) {
  const dx = q.cx - p.cx;
  const dy = q.cy - p.cy;
  // one card above the other (a tree link, or a line between trees): put the
  // label in the middle of the vertical gap, on the line. A slanted line can run
  // behind a neighbouring card, so "middle of the visible part" is not enough.
  const [hi, lo] = p.cy <= q.cy ? [p, q] : [q, p];
  const gapTop = hi.cy + hi.h / 2;
  const gapBottom = lo.cy - lo.h / 2;
  if (gapBottom > gapTop && dy) {
    const ly = (gapTop + gapBottom) / 2;
    return { lx: p.cx + (dx * (ly - p.cy)) / dy, ly };
  }
  const exit = (b) => Math.min(dx ? b.w / 2 / Math.abs(dx) : Infinity, dy ? b.h / 2 / Math.abs(dy) : Infinity);
  const t1 = Math.min(exit(p), 1);
  const t2 = Math.max(1 - exit(q), 0);
  const t = t1 < t2 ? (t1 + t2) / 2 : 0.5; // overlapping cards: plain midpoint
  return { lx: p.cx + dx * t, ly: p.cy + dy * t };
}
