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

const clampSeconds = (s, hi = 2.4) => Math.round(Math.min(hi, Math.max(0.35, s)) * 100) / 100;

/** Seconds for one dash period of the flow: faster links flow faster.
 *  Gigabit ~0.45 s, Wi-Fi (no speed given) in the middle, 100 Mbit ~1.3 s.
 *  Where real traffic is known (edge.traffic, Mbit/s from router / switch
 *  counters) the flow follows it instead: busy lines run, idle ones crawl. */
export function flowSeconds(edge) {
  if (edge.traffic != null) {
    // 1000 Mbit/s → 0.35 s, 100 → 0.75, 10 → 1.6, 1 → 2.45, idle → 3.2
    return clampSeconds(2.45 - 0.85 * Math.log10(Math.max(edge.traffic, 0.1)), 3.2);
  }
  const mbit = edge.speed ?? speedMbit(edge.label); // edge.speed: automatic link speed (linkspeed.js)
  if (mbit != null) {
    // log scale: 1000 → 0.45, 100 → 1.3, 10 → 2.15; clamped
    const s = 1.3 - 0.85 * Math.log10(mbit / 100);
    return Math.round(Math.min(2.4, Math.max(0.35, s)) * 100) / 100;
  }
  return { wifi: 0.8, virtual: 0.6, tailscale: 1.0, pangolin: 1.0, internet: 0.6 }[edge.kind] ?? 0.9;
}

const UP = new Set(['online', 'static']);

/** Is data flowing on this line? Both ends must be up; a Tailscale or Pangolin
 *  overlay line follows the state of the device's tunnel. */
export function isActive(edge, status) {
  const st = (id) => status?.[id]?.state;
  if (edge.vpn) return status?.[edge.b]?.[edge.kind || 'tailscale']?.state === 'online' && UP.has(st(edge.a) || 'static');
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

const overlaps = (a, b) => a.l < b.r && b.l < a.r && a.t < b.b && b.t < a.b;

/**
 * Final spot for one label: its preferred point if that is free, otherwise the
 * nearest free point along its own line (so it still labels that line), and
 * as a last resort the nearest free point sideways from the preferred one.
 * Free = not over a card, a location heading or a label placed before it.
 * seg {x1,y1,x2,y2}, at {lx,ly}, size {w,h}, obstacles [{l,t,r,b}]; returns {lx,ly}.
 */
export function placeLabel(seg, at, size, obstacles, pad = 3) {
  const rect = (x, y) => ({ l: x - size.w / 2 - pad, r: x + size.w / 2 + pad, t: y - size.h / 2 - pad, b: y + size.h / 2 + pad });
  const free = (x, y) => !obstacles.some((o) => overlaps(rect(x, y), o));
  if (free(at.lx, at.ly)) return at;
  const dx = seg.x2 - seg.x1;
  const dy = seg.y2 - seg.y1;
  const len = Math.hypot(dx, dy);
  if (!len) return at;
  // where the preferred point sits on the line, then try outwards from it
  const t0 = Math.min(1, Math.max(0, ((at.lx - seg.x1) * dx + (at.ly - seg.y1) * dy) / (len * len)));
  const step = Math.max(4 / len, 0.01);
  for (let k = 1; k * step <= 1; k++) {
    for (const t of [t0 - k * step, t0 + k * step]) {
      if (t < 0.03 || t > 0.97) continue;
      const x = seg.x1 + dx * t;
      const y = seg.y1 + dy * t;
      if (free(x, y)) return { lx: x, ly: y };
    }
  }
  // short line with no room (e.g. a narrow gap between rows): shift sideways
  for (let k = 1; k * 4 <= size.w * 1.5; k++) {
    for (const x of [at.lx - k * 4, at.lx + k * 4]) if (free(x, at.ly)) return { lx: x, ly: at.ly };
  }
  return at; // nowhere free: keep the preferred point
}

/**
 * The same for a line with bends: the middle of its longest straight piece where the label is
 * free on that piece, else the next longest. `parts`: `pieces` of lib/route.js, longest first.
 */
export function placeOnWay(parts, size, obstacles, pad = 3) {
  const middle = (s) => ({ lx: (s.x1 + s.x2) / 2, ly: (s.y1 + s.y2) / 2 });
  for (const s of parts) {
    const at = placeLabel(s, middle(s), size, obstacles, pad);
    const r = { l: at.lx - size.w / 2 - pad, r: at.lx + size.w / 2 + pad, t: at.ly - size.h / 2 - pad, b: at.ly + size.h / 2 + pad };
    if (!obstacles.some((o) => overlaps(r, o))) return at;
  }
  return middle(parts[0]);
}

/**
 * Arc layout: where each child of one parent goes so the children wrap around
 * the parent's lower half (a half-ellipse) instead of a flat row.
 * parent {cx, cy}; children [{cx, cy, w}] all on one row below it.
 * Returns a vertical offset in px per child: negative = lifted (the outer ones,
 * towards the parent's height), positive = lowered (the middle ones, so the arc
 * has some depth on a wide row; the row needs that much extra room below).
 */
export function arcOffsets(parent, children, { flat = 0.32, maxExtra = 150 } = {}) {
  if (children.length < 3) return children.map(() => 0);
  const depth = children[0].cy - parent.cy;
  if (depth <= 0) return children.map(() => 0);
  const reach = Math.max(...children.map((c) => Math.abs(c.cx - parent.cx) + c.w / 2));
  // vertical radius: proportional to the width, at least the row distance
  const v = Math.max(depth, Math.min(reach * flat, depth + maxExtra));
  return children.map((c) => {
    const t = (c.cx - parent.cx) / reach;
    return Math.round(v * Math.sqrt(Math.max(0, 1 - t * t)) - depth);
  });
}

/**
 * Where a line meets two cards that have no socket for it: the middle of the
 * card edge that faces the other card, so a line never runs under its own
 * card. One card below the other (its top under the first one's bottom) →
 * bottom edge to top edge; otherwise side to side. p, q: {cx, cy, w, h}.
 * → {a: {cx, cy, side}, b: {cx, cy, side}}, side = top | bottom | left | right
 */
export function edgeAnchors(p, q) {
  const at = (r, side) => ({
    side,
    cx: side === 'left' ? r.cx - r.w / 2 : side === 'right' ? r.cx + r.w / 2 : r.cx,
    cy: side === 'top' ? r.cy - r.h / 2 : side === 'bottom' ? r.cy + r.h / 2 : r.cy,
  });
  if (q.cy - q.h / 2 >= p.cy + p.h / 2) return { a: at(p, 'bottom'), b: at(q, 'top') };
  if (p.cy - p.h / 2 >= q.cy + q.h / 2) return { a: at(p, 'top'), b: at(q, 'bottom') };
  return q.cx >= p.cx ? { a: at(p, 'right'), b: at(q, 'left') } : { a: at(p, 'left'), b: at(q, 'right') };
}
