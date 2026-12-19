// Zoom and pan of the network map (TopologyMap.svelte): pure maths, no DOM.
//
// A view is {k, x, y}: the map layer is drawn with
// `transform: translate(x px, y px) scale(k)` and `transform-origin: 0 0`, so a
// map point (mx, my) lands at (x + mx·k, y + my·k) in the viewport.
// `content` is the map's own size at 100 % {w, h}; `port` the viewport {w, h}.

export const MIN_K = 0.25;
export const MAX_K = 3;
export const STEP = 1.25; // one button press / key
export const DRAG_PX = 5; // a pointer that moved less than this is a click
export const DRAG_PX_TOUCH = 10; // fingers wobble more

export const clampK = (k) => Math.min(MAX_K, Math.max(MIN_K, Number.isFinite(k) ? k : 1));

/**
 * Keep the map findable. A dimension larger than the viewport cannot be pulled
 * past its edges (like a scrolled page); a smaller one stays inside the viewport.
 */
export function clampPan(view, content, port) {
  const axis = (pos, size, room) => {
    const s = size * view.k;
    const lo = Math.min(0, room - s);
    const hi = Math.max(0, room - s);
    return Math.min(hi, Math.max(lo, pos));
  };
  return { k: view.k, x: axis(view.x, content.w, port.w), y: axis(view.y, content.h, port.h) };
}

/** Zoom to `k` keeping the viewport point (px, py) over the same map point. */
export function zoomTo(view, k, px, py) {
  const nk = clampK(k);
  const r = nk / view.k;
  return { k: nk, x: px - (px - view.x) * r, y: py - (py - view.y) * r };
}

export const zoomBy = (view, factor, px, py) => zoomTo(view, view.k * factor, px, py);

/**
 * Whole map in the viewport, centred horizontally, top-aligned (the map has its
 * own padding). Never enlarged above 100 %: a small map is shown at its real size.
 */
export function fitView(content, port) {
  if (!content.w || !content.h || !port.w || !port.h) return { k: 1, x: 0, y: 0 };
  const k = clampK(Math.min(1, port.w / content.w, port.h / content.h));
  return clampPan({ k, x: (port.w - content.w * k) / 2, y: 0 }, content, port);
}

/**
 * The view a map starts in: fit when it is larger than the viewport, else 100 %.
 * On a phone (compact) the layout is already as wide as the screen and only
 * long, so it starts at 100 % at the top: fitting the height would shrink it to
 * an unreadable strip.
 */
export function startView(content, port, compact = false) {
  if (compact) return clampPan({ k: 1, x: 0, y: 0 }, content, port);
  if (content.w <= port.w && content.h <= port.h) return clampPan({ k: 1, x: (port.w - content.w) / 2, y: 0 }, content, port);
  return fitView(content, port);
}

/** Pinch: two fingers from (a0, b0) to (a, b); the map point under the first midpoint follows the midpoint. */
export function pinchView(start, a0, b0, a, b) {
  const d0 = Math.hypot(b0.x - a0.x, b0.y - a0.y) || 1;
  const d = Math.hypot(b.x - a.x, b.y - a.y) || d0;
  const k = clampK(start.k * (d / d0));
  const m0 = { x: (a0.x + b0.x) / 2, y: (a0.y + b0.y) / 2 };
  const m = { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 };
  const mx = (m0.x - start.x) / start.k;
  const my = (m0.y - start.y) / start.k;
  return { k, x: m.x - mx * k, y: m.y - my * k };
}

/** Did a pointer move far enough from where it went down to be a drag, not a click? */
export const isDrag = (dx, dy, threshold = DRAG_PX) => Math.hypot(dx, dy) >= threshold;

/**
 * What a wheel event over the map means.
 * - ctrlKey: a trackpad pinch (browsers send it as ctrl + wheel) or ctrl + wheel → zoom;
 * - a trackpad two-finger scroll → pan. Chrome and Safari report wheelDeltaY as
 *   exactly −3 × deltaY for a trackpad, a mouse wheel gives notches of 120;
 *   sideways movement (deltaX, or shift + wheel) is always a pan;
 * - a plain mouse wheel → zoom at the cursor, like an online map.
 */
export function wheelIntent(e) {
  if (e.ctrlKey || e.metaKey) return 'zoom';
  if (e.shiftKey || e.deltaX) return 'pan';
  if (e.wheelDeltaY) return e.wheelDeltaY === -3 * e.deltaY ? 'pan' : 'zoom';
  return 'zoom';
}

/** Zoom factor for one wheel event (lines/pages normalised to pixels). */
export function wheelFactor(e) {
  const px = e.deltaY * (e.deltaMode === 1 ? 16 : e.deltaMode === 2 ? 400 : 1);
  // a pinch sends many small deltas, a mouse notch ~100 (also with ctrl held):
  // both end up at a comfortable step
  const rate = e.ctrlKey && Math.abs(px) < 50 ? 0.01 : 0.002;
  return Math.exp(-Math.max(-300, Math.min(300, px)) * rate);
}

/** Pan delta for one wheel event (the map moves against the scroll). */
export function wheelPan(e) {
  const unit = e.deltaMode === 1 ? 16 : e.deltaMode === 2 ? 400 : 1;
  // shift + wheel on a mouse scrolls sideways
  if (e.shiftKey && !e.deltaX) return { dx: -e.deltaY * unit, dy: 0 };
  return { dx: -e.deltaX * unit, dy: -e.deltaY * unit };
}

// --- remembering the view ------------------------------------------------------

/**
 * A view is saved as the map point in the middle of the viewport, so it survives
 * a different window size.
 */
export const toSaved = (view, port, sig) => ({
  k: view.k,
  cx: (port.w / 2 - view.x) / view.k,
  cy: (port.h / 2 - view.y) / view.k,
  sig,
});

export function fromSaved(saved, port) {
  const k = clampK(saved.k);
  return { k, x: port.w / 2 - saved.cx * k, y: port.h / 2 - saved.cy * k };
}

/** What the map looks like, in the terms that decide a re-fit: its locations and how many devices. */
export const layoutSig = (siteIds, nodeCount) => ({ sites: [...siteIds].sort().join(','), n: nodeCount });

/**
 * Re-fit (drop a remembered view) when the map changed a lot: a location was
 * added or removed, or the number of devices changed by more than a quarter
 * (at least 3). A few devices more or less keep the view the user chose.
 */
export function layoutChanged(before, now) {
  if (!before || !now) return true;
  if (before.sites !== now.sites) return true;
  return Math.abs(now.n - before.n) > Math.max(2, before.n * 0.25);
}

/** A saved view from storage, or null when missing or malformed. */
export function parseSaved(text) {
  try {
    const v = JSON.parse(text);
    if (!v || typeof v !== 'object') return null;
    if (v.auto === true) return { auto: true, sig: v.sig ?? null };
    if (![v.k, v.cx, v.cy].every(Number.isFinite)) return null;
    return { k: v.k, cx: v.cx, cy: v.cy, sig: v.sig ?? null };
  } catch {
    return null;
  }
}
