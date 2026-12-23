<script>
  import { onMount, tick } from 'svelte';
  import { NODE_ICONS, LINK_ICONS } from '../lib/icons.js';
  import { statusText } from '../lib/status.js';
  import { isAbsent, stateOf } from '../lib/absence.js';
  import { offerOf } from '../lib/address.js';
  import { t } from '../lib/i18n.svelte.js';
  import { arcOffsets, edgeAnchors, flowSeconds, isActive, labelPoint, placeLabel } from '../lib/flow.js';
  import { litPath } from '../lib/path.js';
  import { withLinkLabels } from '../lib/linkspeed.js';
  import { portPlans, socketEnds, socketRows } from '../lib/sockets.js';
  import {
    DRAG_PX, DRAG_PX_TOUCH, MAX_K, MIN_K, STEP, clampPan, fitView, fromSaved, isDrag, layoutChanged, layoutSig, parseSaved,
    pinchView, startView, toSaved, wheelFactor, wheelIntent, wheelPan, zoomBy, zoomTo,
  } from '../lib/zoom.js';

  /**
   * view:   {sites: [{id, name, position, levels: [[nodeId]]}], edges: [{a, b, kind, label}]}
   * nodes:  {id: node} from the public config
   * status: {id: status} from /api/status
   */
  // onsite(kind, siteId): 'site' | 'add' | 'find' | 'newsite' (shown only when canEdit)
  // onmapclick(): a click into the map (not a pan-drag, not the zoom buttons)
  let { view, nodes, status, onselect, onsite = null, onwidth = null, onmapclick = null, canEdit = false } = $props();

  // Width of a location's box: dragged by its right edge (logged-in only),
  // saved through `onwidth(siteId, px | null)`. With a width the rows wrap into
  // a grid. `widths` holds the live value while dragging / until the reload.
  let widths = $state({});
  const widthOf = (site) => (site.id in widths ? widths[site.id] : site.width) || null;
  const MIN_W = 220;
  let drag = null;

  function gripDown(ev, site) {
    const el = ev.currentTarget.closest('.tree');
    drag = { id: site.id, x: ev.clientX, w: el.offsetWidth, moved: false };
    ev.currentTarget.setPointerCapture(ev.pointerId);
    ev.preventDefault();
  }
  function gripMove(ev) {
    if (!drag) return;
    // the boxes are centred, so the edge moves half as much as the width grows
    // pointer pixels are screen pixels: divide by the zoom to get map pixels
    const w = Math.round(Math.min(4000, Math.max(MIN_W, drag.w + (2 * (ev.clientX - drag.x)) / cam.k)));
    if (Math.abs(ev.clientX - drag.x) > 2) drag.moved = true;
    if (drag.moved) widths = { ...widths, [drag.id]: w };
  }
  function gripUp() {
    if (!drag) return;
    const { id, moved } = drag;
    drag = null;
    if (moved) onwidth?.(id, widths[id]);
  }
  function gripReset(site) {
    widths = { ...widths, [site.id]: null };
    onwidth?.(site.id, null);
  }
  function gripKey(ev, site) {
    const step = ev.shiftKey ? 100 : 20;
    const cur = widthOf(site) || ev.currentTarget.closest('.tree').offsetWidth;
    if (ev.key === 'ArrowLeft' || ev.key === 'ArrowRight') {
      const w = Math.max(MIN_W, cur + (ev.key === 'ArrowRight' ? step : -step));
      widths = { ...widths, [site.id]: w };
      onwidth?.(site.id, w);
      ev.preventDefault();
    }
  }

  let mapEl;
  const cardEls = {};
  let size = $state({ w: 0, h: 0 });
  let lines = $state([]);
  let hovered = $state(null);

  // Below this width the trees stack and each row of children wraps (see the
  // matching @media block in <style>); keep the two numbers in step.
  const COMPACT = '(max-width: 760px)';

  const topSites = $derived(view.sites.filter((s) => s.position !== 'bottom'));
  const bottomSites = $derived(view.sites.filter((s) => s.position === 'bottom'));

  // The Tailscale layer: a dashed line from the tailnet node to every physical
  // device the backend found in the tailnet (status[id].tailscale.via).
  const edges = $derived.by(() => {
    const have = new Set(view.edges.flatMap((e) => [`${e.a}|${e.b}`, `${e.b}|${e.a}`]));
    const vpn = [];
    for (const [id, s] of Object.entries(status || {})) {
      const via = s?.tailscale?.via;
      if (via && nodes[via] && nodes[id] && !have.has(`${via}|${id}`)) {
        vpn.push({ a: via, b: id, kind: 'tailscale', label: s.tailscale.ip || '', vpn: true });
      }
    }
    // automatic link speeds (status[child].link) fill in what the manual label leaves out
    const tree = withLinkLabels(view.edges, status, (e) => nodes[e.b]?.parent === e.a, t);
    return vpn.length ? [...tree, ...vpn] : tree;
  });
  const edgeKey = $derived(edges.map((e) => `${e.a}|${e.b}`).join(','));
  // the flow speed follows live traffic, which changes without a re-measure
  const liveEdge = $derived(new Map(edges.map((e) => [`${e.a}|${e.b}`, e])));
  // label texts change when a speed arrives: the labels have to be placed again
  const labelKey = $derived(edges.map((e) => e.label || '').join('|'));

  // Routers / switches / APs with a port count (`ports`) draw their sockets on
  // the card; tree lines end in them (see sockets.js and measure()).
  const plans = $derived(portPlans(nodes));
  const nameOf = (id) => nodes[id]?.name || id;
  const sockLit = (a, b) => !!lit?.edges.has(`${a}|${b}`);

  // hovered device: its own links plus the way up to the top of its tree
  const lit = $derived(hovered ? litPath(hovered, edges, (id) => nodes[id]?.parent) : null);
  const neighbours = $derived(lit?.nodes ?? null);

  // Position of a card in the map as laid out, ignoring its own lift (offset*
  // ignore transforms/translate), so arranging is stable between measurements.
  function layoutBox(el) {
    let x = 0, y = 0, e = el;
    while (e && e !== mapEl) { x += e.offsetLeft; y += e.offsetTop; e = e.offsetParent; }
    return { l: x, t: y, r: x + el.offsetWidth, b: y + el.offsetHeight, cx: x + el.offsetWidth / 2, cy: y + el.offsetHeight / 2, w: el.offsetWidth };
  }

  // Children of a router/switch/… wrap around its lower half when they fit in
  // one row (arcOffsets): outer ones are lifted towards the parent — never into
  // another card or above the location's heading — and the middle ones are
  // lowered, with that much extra room added below the row. Wrapped rows and
  // phones keep the flat grid.
  function arrange(compact) {
    const off = {};
    for (const el of mapEl.querySelectorAll('.level')) el.style.marginBottom = '';
    if (!compact) {
      for (const site of view.sites) {
        const head = mapEl.querySelector(`section.tree[aria-label="${CSS.escape(site.name)}"] .thead`);
        const top = head ? layoutBox(head).b + 8 : -Infinity;
        for (let i = 1; i < site.levels.length; i++) {
          // fresh boxes: rows above may have grown
          const box = (id) => (cardEls[id] ? layoutBox(cardEls[id]) : null);
          const eff = (id) => { const b = box(id); const o = off[id] || 0; return b && { ...b, t: b.t + o, b: b.b + o, cy: b.cy + o }; };
          const groups = {};
          for (const id of site.levels[i]) {
            const p = nodes[id]?.parent;
            if (p && cardEls[p] && cardEls[id]) (groups[p] ||= []).push(id);
          }
          let sink = 0;
          const placed = [];
          for (const [p, ids] of Object.entries(groups)) {
            const kids = ids.map(box);
            if (new Set(kids.map((k) => Math.round(k.t))).size > 1) continue; // wrapped
            const want = arcOffsets(eff(p), kids);
            const others = Object.keys(cardEls).filter((id) => !ids.includes(id) && cardEls[id]).map(eff);
            ids.forEach((id, k) => {
              let o = want[k];
              const b = kids[k];
              const hits = (v) => b.t + v < top || [...others, ...placed].some((x) =>
                b.l - 12 < x.r && x.l < b.r + 12 && b.t + v - 12 < x.b && x.t < b.b + v + 12);
              while (o < 0 && hits(o)) o += 4;
              if (o) off[id] = o;
              if (o > sink) sink = o;
              placed.push({ ...b, t: b.t + o, b: b.b + o });
            });
          }
          if (sink) {
            const level = cardEls[site.levels[i][0]]?.parentElement;
            if (level) level.style.marginBottom = `${sink}px`;
          }
        }
      }
    }
    for (const [id, el] of Object.entries(cardEls)) {
      if (!el) continue;
      const v = off[id] ? `0 ${off[id]}px` : '';
      if (el.style.translate !== v) el.style.translate = v;
    }
  }

  function measure() {
    if (!mapEl) return;
    const compact = window.matchMedia(COMPACT).matches;
    arrange(compact);
    // The map layer is zoomed (transform), and getBoundingClientRect() gives
    // screen pixels: subtract the layer's corner and divide by the zoom it is
    // drawn at right now (read from the DOM, so a running transition is right too).
    const { mr, k } = mapScale();
    // offset*, not scroll*: the svg itself would keep scrollHeight from shrinking
    size = { w: mapEl.offsetWidth, h: mapEl.offsetHeight };
    const box = (el) => {
      const r = el.getBoundingClientRect();
      const x = (r.left - mr.left) / k;
      const y = (r.top - mr.top) / k;
      const w = r.width / k, h = r.height / k;
      return { cx: x + w / 2, cy: y + h / 2, w, h, top: y, bottom: y + h };
    };
    // a socket on a card (data-sock), or null for the card's centre
    const sockAt = (id, key) => {
      const el = key ? cardEls[id]?.querySelector(`[data-sock="${key}"]`) : null;
      return el ? box(el) : null;
    };
    lines = edges
      .filter((e) => cardEls[e.a] && cardEls[e.b])
      .map((e) => {
        const p = box(cardEls[e.a]);
        const q = box(cardEls[e.b]);
        // a tree link into a device with a port count ends in its socket / antenna
        const ends = !e.vpn && nodes[e.b]?.parent === e.a ? socketEnds(plans, e.a, e.b) : { a: null, b: null };
        const sockA = sockAt(e.a, ends.a);
        const sockB = sockAt(e.b, ends.b);
        // without a socket the line ends on the card's edge (the side facing the
        // other end), not in its middle under the card
        const anchor = edgeAnchors(sockA || p, sockB || q);
        const sa = sockA || anchor.a;
        const sb = sockB || anchor.b;
        let { lx, ly } = labelPoint(p, q);
        // When a row of children wraps, the midpoint of a line to the second
        // row lands behind a card of the first row. Put the label in the gap
        // just above the child instead, on the line itself.
        const treeEl = cardEls[e.a].closest('.tree');
        const sameTree = treeEl === cardEls[e.b].closest('.tree');
        if ((compact || treeEl?.classList.contains('fixed')) && sameTree) {
          const [hi, lo] = p.cy <= q.cy ? [p, q] : [q, p];
          const y = lo.top - 18;
          if (y > hi.bottom && lo.cy !== hi.cy) {
            ly = y;
            lx = hi.cx + ((lo.cx - hi.cx) * (y - hi.cy)) / (lo.cy - hi.cy);
          }
        }
        // the label stays at its height, but on the line as drawn (socket to socket)
        if ((sa !== p || sb !== q) && sa.cy !== sb.cy) {
          const k = (ly - sa.cy) / (sb.cy - sa.cy);
          if (k > 0 && k < 1) lx = sa.cx + (sb.cx - sa.cx) * k;
        }
        return { ...e, x1: sa.cx, y1: sa.cy, x2: sb.cx, y2: sb.cy, lx, ly, dotA: !sockA, dotB: !sockB };
      });
    tick().then(placeLabels);
    placeView(compact);
  }

  // screen rect of the map layer and the zoom it is drawn at
  function mapScale() {
    const mr = mapEl.getBoundingClientRect();
    return { mr, k: mapEl.offsetWidth ? mr.width / mapEl.offsetWidth : 1 };
  }

  // Labels must not cover each other, a card or a location heading: each one
  // keeps its preferred point if free, otherwise slides along its own line to
  // the nearest free spot (see placeLabel). Tree links first, then the long
  // lines between trees (Tailscale), which have more room to move.
  function placeLabels() {
    if (!mapEl) return;
    const els = mapEl.querySelectorAll('.elabel');
    const labelled = lines.filter((e) => e.label);
    if (els.length !== labelled.length) return;
    const { mr, k } = mapScale();
    const rel = (el) => {
      const r = el.getBoundingClientRect();
      return { l: (r.left - mr.left) / k, t: (r.top - mr.top) / k, r: (r.right - mr.left) / k, b: (r.bottom - mr.top) / k };
    };
    const obstacles = [
      ...Object.values(cardEls).filter(Boolean).map(rel),
      ...[...mapEl.querySelectorAll('.thead')].map(rel),
    ];
    const tree = (id) => cardEls[id]?.closest('.tree');
    const order = labelled.map((e, i) => ({ e, i, cross: tree(e.a) !== tree(e.b) }))
      .sort((a, b) => a.cross - b.cross);
    const placed = new Map();
    for (const { e, i } of order) {
      const size = { w: els[i].offsetWidth, h: els[i].offsetHeight };
      const at = placeLabel(e, { lx: e.lx, ly: e.ly }, size, obstacles);
      placed.set(e, at);
      obstacles.push({ l: at.lx - size.w / 2, r: at.lx + size.w / 2, t: at.ly - size.h / 2, b: at.ly + size.h / 2 });
    }
    lines = lines.map((e) => (placed.has(e) ? { ...e, ...placed.get(e) } : e));
  }

  // ---- zoom and pan (lib/zoom.js) -------------------------------------------
  // The whole map (cards, lines, labels, sockets) is one layer moved with
  // `translate(x, y) scale(k)`; the layout inside it stays the automatic one.
  // `auto`: the view follows the start view (fit when the map is larger than
  // the viewport, else 100 %) until the user zooms or pans; then that view is
  // kept and remembered per browser. A remembered view is dropped (re-fit) when
  // the layout changed a lot: a location added or removed, or the number of
  // devices changed by more than a quarter (layoutChanged).
  let wrapEl;
  let cam = $state({ k: 1, x: 0, y: 0 });
  let ready = $state(false); // hidden until the first view is placed: no jump from 100 % to fit
  let moving = $state(false); // will-change only while moving (crisp text at rest)
  let smooth = $state(false); // a short transition for buttons and keys
  let auto = true;
  let viewSig = null; // the layout the current manual view belongs to
  let content = { w: 0, h: 0 };
  let port = { w: 0, h: 0 };
  let mode = null; // 'wide' | 'narrow': a view is remembered for each
  const sigNow = () => layoutSig(view.sites.map((s) => s.id), Object.keys(nodes || {}).length);
  const storeKey = () => `lunetka.mapView.${mode}`;

  function readSaved() {
    try { return parseSaved(localStorage.getItem(storeKey())); } catch { return null; }
  }
  let saveTimer;
  function remember() {
    clearTimeout(saveTimer);
    saveTimer = setTimeout(() => {
      try {
        localStorage.setItem(storeKey(), JSON.stringify(auto ? { auto: true } : toSaved(cam, port, viewSig)));
      } catch { /* private mode / full storage: the view is just not remembered */ }
    }, 300);
  }

  // the viewport changed size: keep the map point in its middle where it was
  function syncPort() {
    const p = { w: wrapEl.clientWidth, h: wrapEl.clientHeight };
    if (p.w === port.w && p.h === port.h) return false;
    if (!auto && port.w && port.h) cam = fromSaved(toSaved(cam, port, null), p);
    port = p;
    return true;
  }

  // after every measure: the first view, re-fit rules, bounds
  function placeView(compact) {
    if (!wrapEl) return;
    const m = compact ? 'narrow' : 'wide';
    syncPort();
    content = { w: mapEl.offsetWidth, h: mapEl.offsetHeight };
    if (m !== mode) {
      // first view, or the window crossed the phone breakpoint: the other layout's view
      mode = m;
      const saved = readSaved();
      if (saved && !saved.auto && !layoutChanged(saved.sig, sigNow())) {
        auto = false;
        viewSig = saved.sig;
        cam = clampPan(fromSaved(saved, port), content, port);
      } else auto = true;
    } else if (!auto && layoutChanged(viewSig, sigNow())) {
      auto = true;
      remember();
    }
    if (auto) cam = startView(content, port, compact);
    else cam = clampPan(cam, content, port);
    ready = true;
  }

  // a view the user chose (zoom, pan, 100 %)
  function setCam(v, { animate = false } = {}) {
    if (auto) viewSig = sigNow();
    auto = false;
    smooth = animate;
    cam = clampPan(v, content, port);
    remember();
  }
  function fit() {
    auto = true;
    smooth = true;
    cam = fitView(content, port);
    remember();
  }
  const centre = () => [port.w / 2, port.h / 2];
  const zoomIn = () => setCam(zoomBy(cam, STEP, ...centre()), { animate: true });
  const zoomOut = () => setCam(zoomBy(cam, 1 / STEP, ...centre()), { animate: true });
  const actual = () => setCam(zoomTo(cam, 1, ...centre()), { animate: true });

  // will-change: transform while moving, dropped shortly after, so the
  // browser draws the text again at the final zoom (sharp, not a scaled bitmap)
  let stillTimer;
  function nudge() {
    moving = true;
    smooth = false;
    clearTimeout(stillTimer);
    stillTimer = setTimeout(() => (moving = false), 160);
  }

  // viewport-local point (for zooming around it) plus the screen point (for
  // pan deltas: they must not change when a finger scrolls the page, see below)
  const local = (ev) => {
    const r = wrapEl.getBoundingClientRect();
    return { x: ev.clientX - r.left, y: ev.clientY - r.top, cx: ev.clientX, cy: ev.clientY };
  };

  // Wheel: a plain mouse wheel zooms at the cursor (the map fills the window
  // below the legend, so there is little page left to scroll; outside the map the
  // page scrolls as usual). A trackpad two-finger scroll pans, a pinch zooms.
  function onwheel(ev) {
    if (!ready) return;
    ev.preventDefault();
    nudge();
    const p = local(ev);
    if (wheelIntent(ev) === 'zoom') setCam(zoomBy(cam, wheelFactor(ev), p.x, p.y));
    else {
      const { dx, dy } = wheelPan(ev);
      setCam({ ...cam, x: cam.x + dx, y: cam.y + dy });
    }
  }

  // Safari's trackpad pinch comes as gesture events, not ctrl + wheel
  let gesture = null;
  function ongesturestart(ev) {
    ev.preventDefault();
    gesture = { k: cam.k, ...local(ev) };
  }
  function ongesturechange(ev) {
    if (!gesture) return;
    ev.preventDefault();
    nudge();
    setCam(zoomTo(cam, gesture.k * ev.scale, gesture.x, gesture.y));
  }
  const ongestureend = () => (gesture = null);

  // Drag (mouse, pen, one finger) pans, two fingers pinch. Started on empty
  // space or on a card; the site width grip and the buttons in site headers
  // keep their own pointer handling. A drag never opens the device drawer: the
  // click after it is swallowed. Pointer capture only once it is a drag, so a
  // plain click still lands on the card.
  const OWN = '.grip, .tact, .newsite, .zoomctl, input, textarea, select, a';
  const pointers = new Map(); // pointerId → local(ev)
  let pan = null; // {id, sx, sy, start: cam, dragging, touch, over}
  let pinch = null; // {a, b, start: cam, ids}
  let swallow = false;
  let panning = $state(false); // grabbing cursor, no text selection

  function onpointerdown(ev) {
    swallow = false;
    if (!ready || ev.target.closest?.(OWN)) return;
    if (ev.pointerType === 'mouse' && ev.button !== 0) return;
    // keys (+ − 0) work once the map was clicked
    if (!ev.target.closest?.('button')) wrapEl.focus({ preventScroll: true });
    pointers.set(ev.pointerId, local(ev));
    if (pointers.size === 2) {
      const [[ia, a], [ib, b]] = [...pointers];
      pinch = { a, b, start: { ...cam }, ids: [ia, ib] };
      pan = null;
      panning = true;
      for (const id of [ia, ib]) try { wrapEl.setPointerCapture(id); } catch { /* already gone */ }
      swallow = true;
    } else if (pointers.size === 1) {
      const p = pointers.get(ev.pointerId);
      pan = { id: ev.pointerId, sx: p.cx, sy: p.cy, start: { ...cam }, dragging: false, touch: ev.pointerType === 'touch', over: 0 };
    }
  }

  function onpointermove(ev) {
    if (!pointers.has(ev.pointerId)) return;
    const p = local(ev);
    pointers.set(ev.pointerId, p);
    if (pinch) {
      const a = pointers.get(pinch.ids[0]);
      const b = pointers.get(pinch.ids[1]);
      if (a && b) {
        nudge();
        setCam(pinchView(pinch.start, pinch.a, pinch.b, a, b));
      }
      return;
    }
    if (!pan || pan.id !== ev.pointerId) return;
    const dx = p.cx - pan.sx;
    const dy = p.cy - pan.sy;
    if (!pan.dragging) {
      if (!isDrag(dx, dy, pan.touch ? DRAG_PX_TOUCH : DRAG_PX)) return;
      pan.dragging = true;
      panning = true;
      swallow = true;
      hovered = null;
      try { wrapEl.setPointerCapture(ev.pointerId); } catch { /* released */ }
      window.getSelection?.()?.removeAllRanges();
    }
    nudge();
    const want = { ...pan.start, x: pan.start.x + dx, y: pan.start.y + dy };
    setCam(want);
    // a finger dragging the map past its top or bottom scrolls the page on
    // instead, so the content above and below the map stays reachable on a phone
    if (pan.touch) {
      const over = want.y - cam.y;
      if (over !== pan.over) window.scrollBy(0, -(over - pan.over));
      pan.over = over;
    }
  }

  function onpointerup(ev) {
    if (!pointers.delete(ev.pointerId)) return;
    if (pinch) {
      pinch = null;
      // the finger left on the glass carries on panning from here
      const [rest] = [...pointers];
      if (!rest) panning = false;
      pan = rest ? { id: rest[0], sx: rest[1].cx, sy: rest[1].cy, start: { ...cam }, dragging: true, touch: true, over: 0 } : null;
      return;
    }
    if (pan?.id === ev.pointerId) pan = null;
    if (!pointers.size) panning = false;
  }

  // the click that ends a drag or pinch is not a click on a card or the map
  function onclickcapture(ev) {
    if (!swallow) return;
    swallow = false;
    ev.stopPropagation();
    ev.preventDefault();
  }
  function onclick(ev) {
    if (!ev.target.closest?.('.zoomctl')) onmapclick?.();
  }

  function onkeydown(ev) {
    if (ev.ctrlKey || ev.metaKey || ev.altKey || ev.target.closest?.('.grip, input, textarea, select')) return;
    // by the character, else by the physical key (a Czech keyboard types é on the 0 key)
    const { key, code } = ev;
    if (key === '+' || key === '=' || (!/^[-_0]$/.test(key) && /^(Equal|NumpadAdd)$/.test(code))) zoomIn();
    else if (key === '-' || key === '_' || key === '−' || /^(Minus|NumpadSubtract)$/.test(code)) zoomOut();
    else if (key === '0' || /^(Digit0|Numpad0)$/.test(code)) fit();
    else return;
    ev.preventDefault();
  }

  // Tab onto a card outside the viewport: bring it in (the browser cannot
  // scroll a transformed layer for us)
  function onfocusin(ev) {
    const card = ev.target.closest?.('.node, .tact, .newsite, .grip');
    if (!card || !ready) return;
    const r = card.getBoundingClientRect();
    const w = wrapEl.getBoundingClientRect();
    const pad = 24;
    let dx = 0, dy = 0;
    if (r.left < w.left + pad) dx = w.left + pad - r.left;
    else if (r.right > w.right - pad) dx = w.right - pad - r.right;
    if (r.top < w.top + pad) dy = w.top + pad - r.top;
    else if (r.bottom > w.bottom - pad) dy = w.bottom - pad - r.bottom;
    if (dx || dy) setCam({ ...cam, x: cam.x + dx, y: cam.y + dy }, { animate: true });
  }

  // The viewport fills the window below the header and legend (at least 60 %
  // of it, so on a short window some page stays visible to scroll by).
  function sizeWrap() {
    if (!wrapEl) return;
    const top = wrapEl.getBoundingClientRect().top + window.scrollY;
    const ih = window.innerHeight;
    const h = Math.max(240, Math.round(ih * 0.6), Math.floor(ih - top));
    if (Math.abs(wrapEl.offsetHeight - h) > 1) wrapEl.style.height = `${h}px`;
  }

  // Lines follow the cards: watch the map and every card, because a card can
  // change height (status text arriving) without the map changing size.
  let ro;

  $effect(() => {
    view; edgeKey; labelKey; widths; // re-measure on topology, Tailscale layer, label or box width changes
    tick().then(() => {
      if (ro) {
        ro.disconnect();
        ro.observe(mapEl);
        for (const el of Object.values(cardEls)) if (el) ro.observe(el);
      }
      measure();
    });
  });

  onMount(() => {
    ro = new ResizeObserver(() => measure());
    ro.observe(mapEl);
    for (const el of Object.values(cardEls)) if (el) ro.observe(el);
    // the viewport: its height follows what is above it (bars, panels) and the
    // window; its size keeps the view's middle and the pan bounds right
    sizeWrap();
    const page = new ResizeObserver(() => sizeWrap());
    page.observe(document.body);
    const portRo = new ResizeObserver(() => {
      if (!ready || !syncPort()) return;
      cam = auto ? startView(content, port, mode === 'narrow') : clampPan(cam, content, port);
    });
    portRo.observe(wrapEl);
    window.addEventListener('resize', sizeWrap);
    // not passive: the wheel and Safari's pinch must not scroll or zoom the page
    const opts = { passive: false };
    wrapEl.addEventListener('wheel', onwheel, opts);
    wrapEl.addEventListener('gesturestart', ongesturestart, opts);
    wrapEl.addEventListener('gesturechange', ongesturechange, opts);
    wrapEl.addEventListener('gestureend', ongestureend);
    return () => {
      ro.disconnect();
      page.disconnect();
      portRo.disconnect();
      window.removeEventListener('resize', sizeWrap);
      wrapEl.removeEventListener('wheel', onwheel, opts);
      wrapEl.removeEventListener('gesturestart', ongesturestart, opts);
      wrapEl.removeEventListener('gesturechange', ongesturechange, opts);
      wrapEl.removeEventListener('gestureend', ongestureend);
      clearTimeout(saveTimer);
      clearTimeout(stillTimer);
    };
  });

  // a line to an unreachable device is passive, like the device itself
  const off = (id) => status?.[id]?.state === 'down' || isAbsent(status?.[id]);
  const isOff = (e) => off(e.a) || off(e.b)
    || (e.vpn && status?.[e.b]?.tailscale?.state === 'down');
  const edgeClass = (e) =>
    !lit ? '' : lit.edges.has(`${e.a}|${e.b}`) ? 'hl' : 'dim';

  // a small connector where lines meet a card edge (one per point, even when
  // several lines leave there); sockets and antennas are drawn on the card itself
  const dots = $derived.by(() => {
    const out = new Map();
    for (const e of lines) {
      for (const [on, x, y] of [[e.dotA, e.x1, e.y1], [e.dotB, e.x2, e.y2]]) {
        if (!on) continue;
        const k = `${Math.round(x)},${Math.round(y)}`;
        const cls = edgeClass(e);
        const d = out.get(k);
        if (!d) out.set(k, { k, x, y, kind: e.kind, cls, off: isOff(e) });
        else {
          if (cls === 'hl' || (cls === '' && d.cls === 'dim')) d.cls = cls;
          if (!isOff(e)) d.off = false;
        }
      }
    }
    return [...out.values()];
  });
</script>

<!-- one RJ45 jack, the same size on every device: body, opening with the
     latch notch, contacts. Used = a plug in it (filled). -->
{#snippet rj45()}
  <svg viewBox="0 0 26 22" aria-hidden="true"><rect class="body" x="1" y="1" width="24" height="20" rx="2.5" /><path
    class="hole" d="M4.5 8.5h3v-3h11v3h3v9h-17z" /><path class="pins" d="M8 14.5h10" /></svg>
{/snippet}

{#snippet tree(site)}
  {@const w = widthOf(site)}
  <section class="tree" class:bottom={site.position === 'bottom'} class:fixed={!!w}
    style:width={w ? `${w}px` : null} aria-label={site.name}>
    {#if canEdit && onwidth}
      <!-- svelte-ignore a11y_no_noninteractive_tabindex -->
      <div class="grip" role="separator" aria-orientation="vertical" tabindex="0"
        aria-label={t('map.resize')} title={t('map.resize_hint')}
        onpointerdown={(ev) => gripDown(ev, site)} onpointermove={gripMove} onpointerup={gripUp}
        onpointercancel={gripUp} ondblclick={() => gripReset(site)} onkeydown={(ev) => gripKey(ev, site)}></div>
    {/if}
    <div class="thead">
      <h2 class="tlabel">{site.name}</h2>
      {#if canEdit && onsite}
        <span class="tacts">
          <button type="button" class="tact" onclick={() => onsite('add', site.id)}
            title={t('map.add_device')} aria-label={t('map.add_device')}>+</button>
          <button type="button" class="tact" onclick={() => onsite('find', site.id)}
            title={t('map.find_devices')} aria-label={t('map.find_devices')}>🔍</button>
          <button type="button" class="tact" onclick={() => onsite('site', site.id)}
            title={t('map.edit_site')} aria-label={t('map.edit_site')}>✎</button>
        </span>
      {/if}
    </div>
    {#if !site.levels.length}<p class="empty">{t('map.site_empty')}</p>{/if}
    {#each site.levels as level, i (i)}
      <div class="level">
        {#each level as id (id)}
          {@const n = nodes[id]}
          {@const s = status[id]}
          {@const pl = plans[id]}
          {@const lanDown = pl ? pl.lan : []}
          {@const rows = socketRows(lanDown.length)}
          <button
            type="button"
            class="node"
            class:hub={n.hub}
            class:ts-node={n.type === 'tailscale'}
            class:dim={neighbours && !neighbours.has(id)}
            class:hl={hovered === id}
            class:off={off(id)}
            class:ported={!!pl}
            style:--prows={pl ? Math.max(1, rows.length) : null}
            bind:this={cardEls[id]}
            onmouseenter={() => (hovered = id)}
            onmouseleave={() => (hovered = null)}
            onfocus={() => (hovered = id)}
            onblur={() => (hovered = null)}
            onclick={() => onselect?.(id)}
          >
            <span class="ic">{@html NODE_ICONS[n.type] || NODE_ICONS.other}</span>
            <span class="nm">{n.name}</span>
            {#if n.meta}<span class="meta">{n.meta}</span>{/if}
            <span class="live">{statusText(s)}</span>
            {#if s?.tailscale && n.monitor?.type !== 'tailscale' && s.reason !== 'this_host'}
              <span class="vpn"><span class="vdot {s.tailscale.state}"></span>Tailscale · {statusText(s.tailscale)}</span>
            {/if}
            {#if pl}
              <span class="pinfo" class:over={pl.over.length > 0}>{t('map.ports_used', { used: pl.used, total: pl.total })}{pl.over.length
                ? ` · ${t('map.ports_over', { count: pl.over.length })}` : ''}</span>
            {/if}
            <span class="sdot {stateOf(s) || 'pending'}"></span>
            {#if offerOf(s)}
              <span class="alertmark" role="img" title={`${t('address.moved_title')}: ${offerOf(s)}`}
                aria-label={`${t('address.moved_title')}: ${offerOf(s)}`}>!</span>
            {/if}
            {#if pl?.wan.length}
              <!-- a router's WAN port(s): on the top edge, towards the parent. A switch / AP has no
                   such port: its uplink is LAN port 1, in the bottom row with the others. -->
              <span class="uplinks" aria-hidden="true">
                {#each pl.wan as w (w.n)}
                  <span class="sock wan" class:used={!!w.id} class:lit={w.id && sockLit(w.id, id)} data-sock="wan-{w.n}"
                    title={w.id ? t('map.port_wan', { name: nameOf(w.id) }) : t('map.port_wan_free')}>{@render rj45()}</span>
                {/each}
              </span>
            {/if}
            {#if pl}
              <span class="ports" aria-hidden="true">
                {#if rows.length}
                  <span class="prows">
                    {#each rows as [from, to] (from)}
                      <span class="prow">
                        {#each lanDown.slice(from, to) as x (x.n)}
                          <span class="sock" class:used={!!x.id} class:up={x.up}
                            class:lit={x.id && (x.up ? sockLit(x.id, id) : sockLit(id, x.id))}
                            class:down={x.id && !x.up && status[x.id]?.state === 'down'} data-sock="lan-{x.n}"
                            title={x.up ? t('map.port_up', { n: x.n, name: nameOf(x.id) })
                              : x.id ? t('map.port', { n: x.n, name: nameOf(x.id) }) : t('map.port_free', { n: x.n })}>{@render rj45()}</span>
                        {/each}
                      </span>
                    {/each}
                  </span>
                {/if}
                {#if pl.over.length}
                  <span class="pover" data-sock="over"
                    title={t('map.ports_over_title', { names: pl.over.map(nameOf).join(', ') })}>+{pl.over.length}</span>
                {/if}
                {#if pl.wifi.length}
                  <span class="antenna" class:lit={pl.wifi.some((c) => sockLit(id, c))} data-sock="wifi"
                    title={t('map.antenna', { names: pl.wifi.map(nameOf).join(', ') })}>{@html LINK_ICONS.wifi}</span>
                {/if}
              </span>
            {/if}
          </button>
        {/each}
      </div>
    {/each}
  </section>
{/snippet}

<!-- svelte-ignore a11y_no_noninteractive_tabindex, a11y_no_noninteractive_element_interactions -->
<div class="wrap" class:panning bind:this={wrapEl} tabindex="0" role="region"
  aria-label={t('map.region')} aria-roledescription={t('map.region_role')}
  onpointerdown={onpointerdown} onpointermove={onpointermove} onpointerup={onpointerup} onpointercancel={onpointerup}
  onclickcapture={onclickcapture} onclick={onclick} onkeydown={onkeydown} onfocusin={onfocusin}>
  <div class="map" class:ready class:moving class:smooth bind:this={mapEl}
    style:transform="translate({Math.round(cam.x)}px, {Math.round(cam.y)}px) scale({cam.k})">
    <svg class="edges" width={size.w} height={size.h} viewBox="0 0 {size.w} {size.h}" aria-hidden="true">
      {#each lines as e, i (e.a + '|' + e.b + '|' + i)}
        <path class="edge {e.kind} {edgeClass(e)}" class:off={isOff(e)} d="M{e.x1} {e.y1} L{e.x2} {e.y2}" />
      {/each}
      <!-- data flowing inside active links: downlink (parent → device) yellow,
           uplink ochre; faster links flow faster -->
      {#each lines.filter((e) => isActive(e, status)) as e, i (e.a + '|' + e.b + '|' + i)}
        <g class="flow {edgeClass(e)}" style="--dur:{flowSeconds(liveEdge.get(`${e.a}|${e.b}`) || e)}s">
          <path class="down" d="M{e.x1} {e.y1} L{e.x2} {e.y2}" />
          <path class="up" d="M{e.x2} {e.y2} L{e.x1} {e.y1}" />
        </g>
      {/each}
    </svg>
    <div class="labels" aria-hidden="true">
      {#each lines.filter((e) => e.label) as e, i (e.a + '|' + e.b + '|' + i)}
        <span class="elabel {edgeClass(e)}" style="left:{e.lx}px; top:{e.ly}px">
          <span class="licon k-{e.kind}">{@html LINK_ICONS[e.kind] || ''}</span>{e.label}
        </span>
      {/each}
    </div>
    <svg class="anchors" width={size.w} height={size.h} viewBox="0 0 {size.w} {size.h}" aria-hidden="true">
      {#each dots as d (d.k)}
        <circle class="adot {d.kind} {d.cls}" class:off={d.off} cx={d.x} cy={d.y} r="3.2" />
      {/each}
    </svg>
    <div class="scene">
      {#if topSites.length}
        <div class="top">{#each topSites as site (site.id)}{@render tree(site)}{/each}</div>
      {/if}
      {#each bottomSites as site (site.id)}{@render tree(site)}{/each}
      {#if canEdit && onsite}
        <button type="button" class="newsite" onclick={() => onsite('newsite', null)}>+ {t('map.add_site')}</button>
      {/if}
    </div>
  </div>
  <div class="zoomctl" role="group" aria-label={t('map.zoom')}>
    <button type="button" onclick={zoomOut} disabled={cam.k <= MIN_K + 1e-6}
      title="{t('map.zoom_out')} (−)" aria-label={t('map.zoom_out')}>−</button>
    <button type="button" class="pct" onclick={actual} title={t('map.zoom_actual')}
      aria-label={t('map.zoom_actual')}>{Math.round(cam.k * 100)} %</button>
    <button type="button" onclick={zoomIn} disabled={cam.k >= MAX_K - 1e-6}
      title="{t('map.zoom_in')} (+)" aria-label={t('map.zoom_in')}>+</button>
    <button type="button" class="fit" onclick={fit} title="{t('map.zoom_fit')} (0)" aria-label={t('map.zoom_fit')}>
      <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M2 6V2h4M10 2h4v4M14 10v4h-4M6 14H2v-4" /></svg>
    </button>
  </div>
</div>

<style>
  /* The viewport: a fixed height (sizeWrap), the map layer moved inside it.
     `clip`, not `hidden`: focusing a card must not scroll it behind our back.
     touch-action none: one finger pans, two pinch (our handlers, not the browser). */
  .wrap {
    position: relative; overflow: hidden; overflow: clip; height: 70vh; touch-action: none;
    outline: none; cursor: grab; overscroll-behavior: contain;
  }
  .wrap.panning { cursor: grabbing; user-select: none; -webkit-user-select: none; }
  .wrap.panning .node { cursor: grabbing; }
  .wrap:focus-visible { box-shadow: inset 0 0 0 2px rgba(74, 168, 255, 0.45); }
  .map {
    position: relative; width: max-content; min-width: 100%; padding: 26px 28px 40px;
    transform-origin: 0 0; visibility: hidden;
  }
  .map.ready { visibility: visible; }
  .map.moving { will-change: transform; }
  .map.smooth { transition: transform 0.18s ease-out; }
  @media (prefers-reduced-motion: reduce) { .map.smooth { transition: none; } }

  .zoomctl {
    position: absolute; right: 14px; bottom: 14px; z-index: 5; display: flex; align-items: center;
    background: var(--panel); border: 1px solid var(--line); border-radius: 10px; padding: 3px;
    box-shadow: 0 2px 8px rgba(0, 0, 0, 0.35); cursor: default;
  }
  .zoomctl button {
    min-width: 30px; height: 28px; border: 0; border-radius: 7px; background: none; color: var(--text);
    font: inherit; font-size: 16px; line-height: 1; cursor: pointer; padding: 0 6px;
  }
  .zoomctl button:hover:not(:disabled), .zoomctl button:focus-visible { background: var(--panel2); outline: none; }
  .zoomctl button:focus-visible { box-shadow: 0 0 0 2px var(--accent); }
  .zoomctl button:disabled { opacity: 0.35; cursor: default; }
  .zoomctl .pct { font-size: 11.5px; min-width: 50px; color: var(--muted); font-variant-numeric: tabular-nums; }
  .zoomctl .fit svg { width: 15px; height: 15px; display: block; fill: none; stroke: currentColor; stroke-width: 1.6; stroke-linecap: round; stroke-linejoin: round; }
  .scene { position: relative; z-index: 2; display: flex; flex-direction: column; align-items: center; gap: 44px; }
  .top { display: flex; flex-wrap: wrap; justify-content: center; align-items: flex-start; gap: 34px; }

  .tree {
    display: flex; flex-direction: column; align-items: center; gap: 40px;
    padding: 18px 16px 24px; border: 1px solid var(--line); border-radius: 16px; background: rgba(255, 255, 255, 0.012);
  }
  .tree.bottom { border-style: dashed; border-color: rgba(179, 107, 255, 0.34); background: rgba(179, 107, 255, 0.03); min-width: min(720px, 100%); }
  .thead { display: flex; align-items: center; gap: 8px; margin: 0 0 -14px; }
  .tlabel { font-size: 12.5px; font-weight: 700; margin: 0; }
  .tacts { display: inline-flex; gap: 2px; opacity: 0.45; transition: opacity 0.15s; }
  .tree:hover .tacts, .tacts:focus-within { opacity: 1; }
  .tact {
    width: 24px; height: 22px; border: 1px solid transparent; border-radius: 6px; background: none;
    color: var(--muted); cursor: pointer; font: inherit; font-size: 13px; line-height: 1; padding: 0;
  }
  .tact:hover, .tact:focus-visible { border-color: var(--line); color: var(--text); background: var(--panel); outline: none; }
  .empty { color: var(--muted); font-size: 12px; margin: 18px 0 0; }
  .newsite {
    border: 1px dashed var(--line); border-radius: 12px; background: none; color: var(--muted);
    padding: 10px 18px; font: inherit; font-size: 12.5px; cursor: pointer;
  }
  .newsite:hover { border-color: var(--accent); color: var(--text); }
  /* cards keep their own height (no stretching to the tallest one in the row) */
  .level { display: flex; justify-content: center; align-items: flex-start; gap: 18px; flex-wrap: nowrap; }
  /* a location with a set width: its rows wrap into a grid */
  .tree { position: relative; box-sizing: border-box; }
  .tree.fixed { min-width: 0; max-width: 100%; }
  .tree.fixed .level { align-self: stretch; flex-wrap: wrap; row-gap: 38px; }
  .grip {
    position: absolute; top: 14px; bottom: 14px; right: -6px; width: 12px; cursor: ew-resize; z-index: 3;
    border-radius: 6px; touch-action: none; outline: none;
  }
  .grip::after {
    content: ''; position: absolute; left: 5px; top: 50%; width: 2px; height: 36px; margin-top: -18px;
    border-radius: 2px; background: var(--line); opacity: 0; transition: opacity 0.15s, background 0.15s;
  }
  .tree:hover .grip::after { opacity: 1; }
  .grip:hover::after, .grip:focus-visible::after, .grip:active::after { background: var(--accent); opacity: 1; }

  .node {
    position: relative; width: 176px; text-align: left; font: inherit; color: var(--text);
    display: flex; flex-direction: column; background: var(--panel); border: 1px solid var(--line);
    border-radius: var(--radius); padding: 11px 22px 11px 44px; cursor: pointer;
    /* not `translate` (the arc lift): lines are measured right after it is set */
    transition: border-color 0.15s, box-shadow 0.15s, transform 0.15s, opacity 0.15s, background 0.15s;
    box-shadow: 0 1px 2px rgba(0, 0, 0, 0.3);
  }
  .node:hover, .node:focus-visible { border-color: var(--accent); transform: translateY(-1px); outline: none; }
  .ic { position: absolute; left: 11px; top: 50%; transform: translateY(-50%); width: 22px; height: 22px; color: var(--muted); }
  .ic :global(svg) { width: 100%; height: 100%; display: block; }
  .nm { font-size: 12.5px; font-weight: 620; line-height: 1.25; }
  .meta { font-size: 10.5px; color: var(--muted); margin-top: 2px; line-height: 1.3; }
  .live { font-size: 10px; margin-top: 3px; color: var(--muted); min-height: 12px; }
  .vpn { font-size: 10px; margin-top: 2px; color: var(--ts); display: flex; align-items: baseline; gap: 4px; line-height: 1.3; }
  .vdot { width: 6px; height: 6px; border-radius: 50%; background: var(--grey); flex: none; transform: translateY(-1px); }
  .vdot.online { background: var(--green); } .vdot.down { background: var(--red); } .vdot.unknown { background: var(--amber); }
  .sdot { position: absolute; right: 9px; top: 9px; width: 9px; height: 9px; border-radius: 50%; background: var(--grey); transition: 0.3s; }
  .sdot.online { background: var(--green); } .sdot.down { background: var(--red); }
  .sdot.unknown { background: var(--amber); } .sdot.static { background: var(--blue); }
  .sdot.absent { background: none; box-shadow: inset 0 0 0 2px var(--grey); }
  .node.dim { opacity: 0.3; }

  /* Port sockets (node.ports): every LAN port along the bottom edge (on a
     switch / AP port 1 is the uplink, highlighted), a router's WAN on the top
     edge, the antenna for Wi-Fi children at the end of the row. They straddle the border, so a line visibly plugs into them. */
  /* every socket has the same size on every device (13 × 11 px); longer rows
     wrap after 8 (socketRows), so a 16-port switch gets two rows */
  .node.ported { padding-bottom: calc(8px + var(--prows, 1) * 14px); }
  .pinfo { font-size: 9.5px; color: var(--muted); margin-top: 3px; letter-spacing: 0.01em; }
  .pinfo.over { color: var(--red); }
  .ports {
    position: absolute; left: 6px; right: 6px; bottom: -6px; display: flex; align-items: flex-end;
    justify-content: center; gap: 5px; pointer-events: auto;
  }
  /* first row (lowest port numbers, filled first) on the edge, where the lines arrive */
  .prows { display: flex; flex-direction: column-reverse; gap: 3px; flex: none; }
  .prow { display: flex; gap: 2px; justify-content: flex-start; }
  .sock { flex: none; width: 13px; height: 11px; border-radius: 2px; transition: box-shadow 0.15s; --c: rgba(255, 255, 255, 0.4); }
  .sock :global(svg) { width: 100%; height: 100%; display: block; overflow: visible; }
  .sock :global(.body) { fill: var(--bg); stroke: var(--c); stroke-width: 2; }
  .sock :global(.hole) { fill: #05080c; stroke: var(--c); stroke-width: 1.3; stroke-linejoin: round; }
  .sock :global(.pins) { stroke: var(--c); stroke-width: 2.6; stroke-dasharray: 1.1 1.1; }
  .sock.used { --c: var(--cable); }
  .sock.used :global(.hole) { fill: var(--cable); }
  .sock.used :global(.pins) { stroke: rgba(0, 0, 0, 0.45); }
  .sock.used.down :global(.hole) { fill: rgba(90, 147, 199, 0.3); }
  .sock.lit { box-shadow: 0 0 0 1.5px var(--accent); }
  .uplinks { position: absolute; top: -6px; left: 50%; transform: translateX(-50%); display: flex; gap: 3px; }
  .sock.up { --c: var(--accent); }
  .sock.up :global(.hole) { fill: var(--accent); }
  .sock.wan { --c: var(--net); }
  .sock.wan.used :global(.hole) { fill: var(--net); }
  .pover {
    flex: none; height: 11px; min-width: 14px; padding: 0 3px; box-sizing: border-box; border-radius: 6px;
    background: var(--red); color: #fff; font-size: 8.5px; font-weight: 700; line-height: 11px; text-align: center;
  }
  .antenna {
    flex: none; width: 15px; height: 15px; box-sizing: border-box; border-radius: 50%; margin-bottom: -2px;
    background: var(--bg); border: 1px solid var(--wifi); color: var(--wifi); padding: 1.5px;
  }
  .antenna :global(svg) { width: 100%; height: 100%; display: block; }
  .antenna.lit { box-shadow: 0 0 0 1.5px var(--accent); }
  /* unreachable: a passive, "disabled" look; full again on hover/focus (still clickable) */
  .node.off { background: var(--bg); border-color: rgba(255, 255, 255, 0.07); box-shadow: none; }
  /* a new IP address waits for an answer: stays bright on a dimmed (down) card */
  .alertmark {
    position: absolute; right: -7px; top: -8px; width: 18px; height: 18px; border-radius: 50%; background: var(--amber);
    color: #1b1300; font-size: 12px; font-weight: 800; line-height: 18px; text-align: center; z-index: 2;
  }
  .node.off > :not(.sdot, .alertmark) { opacity: 0.45; filter: grayscale(1); transition: opacity 0.15s, filter 0.15s; }
  .node.off .sdot { opacity: 0.7; }
  .node.off:hover, .node.off:focus-visible, .node.off.hl { background: var(--panel); border-color: var(--accent); }
  .node.off:hover > *, .node.off:focus-visible > *, .node.off.hl > * { opacity: 1; filter: none; }
  .node.hl { border-color: var(--accent); box-shadow: 0 0 0 2px rgba(74, 168, 255, 0.28); }
  .node.hub { border-color: rgba(74, 168, 255, 0.4); }
  .node.ts-node { border-style: dashed; border-color: rgba(179, 107, 255, 0.55); background: rgba(179, 107, 255, 0.08); }
  .node.ts-node .ic { color: var(--ts); }

  .edges { position: absolute; inset: 0; z-index: 1; pointer-events: none; }
  .edge { fill: none; stroke-width: 2.2; opacity: 0.72; transition: 0.15s; }
  .edge.cable { stroke: var(--cable); }
  .edge.wifi { stroke: var(--wifi); stroke-dasharray: 7 5; }
  .edge.internet { stroke: var(--net); stroke-dasharray: 2 5; stroke-width: 3; }
  .edge.tailscale { stroke: var(--ts); stroke-dasharray: 9 6; opacity: 0.55; }
  .edge.off { opacity: 0.22; }
  .edge.dim { opacity: 0.1; } .edge.hl { opacity: 1; stroke-width: 3.4; }
  .flow path {
    fill: none; stroke-width: 1.5; stroke-linecap: round; stroke-dasharray: 3 13;
    animation: flow var(--dur) linear infinite;
  }
  .flow .down { stroke: #ffd84a; }
  .flow .up { stroke: #c98a2e; animation-delay: calc(var(--dur) / -2); }
  .flow { opacity: 0.85; transition: opacity 0.15s; }
  .flow.dim { opacity: 0.08; }
  @keyframes flow { to { stroke-dashoffset: -16; } }
  @media (prefers-reduced-motion: reduce) { .flow { display: none; } }

  .labels { position: absolute; inset: 0; z-index: 2; pointer-events: none; }
  /* above the cards: the dot sits on the card's border */
  .anchors { position: absolute; inset: 0; z-index: 3; pointer-events: none; }
  .adot { fill: var(--bg); stroke-width: 1.6; stroke: var(--cable); transition: opacity 0.15s; }
  .adot.wifi { stroke: var(--wifi); } .adot.internet { stroke: var(--net); } .adot.tailscale { stroke: var(--ts); }
  .adot.off { opacity: 0.35; } .adot.dim { opacity: 0.15; } .adot.hl { stroke: var(--accent); }
  .elabel {
    position: absolute; transform: translate(-50%, -50%); display: inline-flex; align-items: center; gap: 4px;
    background: var(--bg); border: 1px solid var(--line); color: var(--text); font-size: 10px;
    padding: 2px 7px 2px 5px; border-radius: 20px; white-space: nowrap; font-weight: 500;
  }
  .elabel.dim { opacity: 0.14; } .elabel.hl { border-color: var(--accent); }

  /* Narrow screens: stack the sites, let each row of children wrap into as
     many columns as fit (two on a phone), and keep the map inside the
     viewport. Lines and labels are measured from the DOM, so they follow. */
  @media (max-width: 760px) {
    .map { width: auto; padding: 18px 10px 30px; }
    .zoomctl { right: 10px; bottom: 10px; }
    .zoomctl button { height: 36px; min-width: 38px; }
    .scene { align-items: stretch; gap: 32px; }
    .top { flex-direction: column; align-items: stretch; gap: 24px; }
    .tree { padding: 16px 12px 22px; gap: 38px; width: auto !important; }
    .grip { display: none; }
    .tree.bottom { min-width: 0; }
    .level { align-self: stretch; flex-wrap: wrap; gap: 38px 10px; }
    .node { width: calc(50% - 5px); max-width: 176px; min-width: 140px; padding-left: 40px; }
    .ic { left: 10px; }
  }
</style>
