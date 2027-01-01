<script>
  import { onMount, tick } from 'svelte';
  import { NODE_ICONS, LINK_ICONS } from '../lib/icons.js';
  import { statusText } from '../lib/status.js';
  import { isAbsent, stateOf } from '../lib/absence.js';
  import { offerOf } from '../lib/address.js';
  import { t } from '../lib/i18n.svelte.js';
  import { arcOffsets, edgeAnchors, flowSeconds, isActive, labelPoint, placeLabel, placeOnWay } from '../lib/flow.js';
  import { linkLook, meshRoles } from '../lib/links.js';
  import { litPath } from '../lib/path.js';
  import { cardTraffic, siteTraffic, trafficParts, trafficText, withLinkLabels } from '../lib/linkspeed.js';
  import { pathD, pieces, routeAround, routeLength } from '../lib/route.js';
  import { extraEnds, portPlans, socketBlocks, socketEnds, spreadJacks } from '../lib/sockets.js';
  import { canPull, edgePan, hasWifi, keepPlaces, linkTargets, nearest, pluggable, targetsFor } from '../lib/wiring.js';
  import CableLayer from './CableLayer.svelte';
  import WireBar from './WireBar.svelte';
  import {
    DRAG_PX, DRAG_PX_TOUCH, MAX_K, MIN_K, STEP, clampPan, fitView, fromSaved, isDrag, layoutChanged, layoutSig, parseSaved,
    pinchView, startView, toSaved, wheelFactor, wheelIntent, wheelPan, zoomBy, zoomTo,
  } from '../lib/zoom.js';

  /**
   * view:   {sites: [{id, name, position, levels: [[nodeId]]}], edges: [{a, b, kind, label}]}
   * nodes:  {id: node} from the public config
   * list:   the same devices in the order of the config (the order ports are filled in)
   * status: {id: status} from /api/status
   */
  // onsite(kind, siteId): 'site' | 'add' | 'find' | 'newsite' (shown only when canEdit)
  // onmapclick(): a click into the map (not a pan-drag, not the zoom buttons)
  // onwire(change): plug a cable (the wiring mode), see `wire` in App.svelte; null = no such mode
  let { view, nodes, list = Object.values(nodes), status, onselect, onwire = null, onsite = null, onwidth = null, onmapclick = null, canEdit = false } = $props();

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

  // in the wiring mode the cards stay where they were when it was opened (see keepPlaces)
  let wiring = $state(false);
  let base = $state.raw(null); // {sites, parents}
  const parentOf = (id) => nodes[id]?.parent;
  const drawn = $derived(wiring && base ? keepPlaces(base, view.sites, parentOf) : { sites: view.sites, parents: null });
  const topSites = $derived(drawn.sites.filter((s) => s.position !== 'bottom'));
  const bottomSites = $derived(drawn.sites.filter((s) => s.position === 'bottom'));
  const mesh = $derived(meshRoles(Object.values(nodes)));
  const isTreeLink = (e) => !e.vpn && !e.extra && nodes[e.b]?.parent === e.a;

  // The Tailscale and Pangolin layers: a dashed line from the tailnet node to every physical
  // device the backend found in the tailnet (status[id].tailscale.via), and from the Pangolin
  // node to every device that runs a site's connector (status[id].pangolin.via).
  const edges = $derived.by(() => {
    const have = new Set(view.edges.flatMap((e) => [`${e.a}|${e.b}`, `${e.b}|${e.a}`]));
    const vpn = [];
    for (const [id, s] of Object.entries(status || {})) {
      for (const kind of ['tailscale', 'pangolin']) {
        const via = s?.[kind]?.via;
        if (via && via !== id && nodes[via] && nodes[id] && !have.has(`${via}|${id}`)) {
          vpn.push({ a: via, b: id, kind, label: s[kind].ip || '', vpn: true });
        }
      }
    }
    // automatic link speeds (status[child].link) fill in what the manual label leaves out
    let x = 0; // the position of an extra link in the config's `links`
    const own = view.edges.map((e) => (e.extra ? { ...e, x: x++ } : e));
    const tree = withLinkLabels(own, status, isTreeLink, t);
    return vpn.length ? [...tree, ...vpn] : tree;
  });
  const edgeKey = $derived(edges.map((e) => `${e.a}|${e.b}`).join(','));
  // the flow speed follows live traffic, which changes without a re-measure
  const liveEdge = $derived(new Map(edges.map((e) => [`${e.a}|${e.b}`, e])));
  // label texts change when a speed arrives: the labels have to be placed again
  const labelKey = $derived(edges.map((e) => e.label || '').join('|'));

  // Routers / switches / APs with a port count (`ports`) draw their sockets on
  // the card; tree lines end in them (see sockets.js and measure()).
  const extras = $derived(view.edges.filter((e) => e.extra));
  // `list`, not `nodes`: ports without a number are filled in the order of the config
  const plans = $derived(portPlans(list, extras));
  // a NAS hangs at the end of its cable: its ports are on the top edge, towards the switch
  const onTop = (id) => nodes[id]?.type === 'nas';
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
      for (const site of drawn.sites) {
        const head = mapEl.querySelector(`section.tree[aria-label="${CSS.escape(site.name)}"] .thead`);
        const top = head ? layoutBox(head).b + 8 : -Infinity;
        for (let i = 1; i < site.levels.length; i++) {
          // fresh boxes: rows above may have grown
          const box = (id) => (cardEls[id] ? layoutBox(cardEls[id]) : null);
          const eff = (id) => { const b = box(id); const o = off[id] || 0; return b && { ...b, t: b.t + o, b: b.b + o, cy: b.cy + o }; };
          const groups = {};
          for (const id of site.levels[i]) {
            const p = drawn.parents ? drawn.parents[id] : parentOf(id);
            // only under a parent in the same location
            if (p && cardEls[p] && cardEls[id] && site.levels.some((r) => r.includes(p))) (groups[p] ||= []).push(id);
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
    // lines between two locations go around the cards in their way (route.js); a few of them
    // keep a growing distance from the cards, so they do not run on top of each other
    const rect = (b) => ({ l: b.cx - b.w / 2, t: b.top, r: b.cx + b.w / 2, b: b.bottom });
    const rects = Object.fromEntries(Object.entries(cardEls).filter(([, el]) => el).map(([id, el]) => [id, rect(box(el))]));
    const avoid = [...Object.values(rects), ...[...mapEl.querySelectorAll('.thead')].map((el) => rect(box(el)))];
    const bounds = { l: 3, t: 3, r: size.w - 3, b: size.h - 3 };
    const sideOf = (id, key) => (key ? (key.startsWith('wan') || (onTop(id) && key.startsWith('lan')) ? 'top' : 'bottom') : undefined);
    let routed = 0;
    const way = (e, ends, sa, sb) => {
      if (e.kind === 'tailscale' || e.vpn || cardEls[e.a].closest('.tree') === cardEls[e.b].closest('.tree')) return null;
      const a = { x: sa.cx, y: sa.cy, card: rects[e.a], side: sideOf(e.a, ends.a) };
      const b = { x: sb.cx, y: sb.cy, card: rects[e.b], side: sideOf(e.b, ends.b) };
      const clear = compact ? 4.5 : 8; // the gap between two cards is 10 px on a phone, 18 px elsewhere
      const pts = routeAround(a, b, avoid, { clear, bounds });
      if (!pts) return null;
      const apart = 5 * Math.min(3, routed++);
      const own = apart ? routeAround(a, b, avoid, { clear: clear + apart, bounds }) : null;
      return own && routeLength(own) < 1.1 * routeLength(pts) ? own : pts;
    };
    const met = edges
      .filter((e) => cardEls[e.a] && cardEls[e.b])
      .map((e) => {
        const p = box(cardEls[e.a]);
        const q = box(cardEls[e.b]);
        // a tree link into a device with a port count ends in its socket / antenna
        const ends = isTreeLink(e) ? socketEnds(plans, e.a, e.b)
          : e.extra ? extraEnds(plans, e.a, e.b, e.x) : { a: null, b: null };
        const sockA = sockAt(e.a, ends.a);
        const sockB = sockAt(e.b, ends.b);
        // without a socket the line ends on the card's edge (the side facing the
        // other end), not in its middle under the card
        const anchor = edgeAnchors(sockA || p, sockB || q);
        return { e, p, q, ends, sockA, sockB, sa: sockA || anchor.a, sb: sockB || anchor.b };
      });
    // a card without a port count: a jack for every cable, side by side (spreadJacks)
    const cable = (e) => ['cable', 'fiber'].includes(linkLook(e));
    const loose = met.flatMap((m) => [['sa', m.e.a, m.p, m.q, m.sockA], ['sb', m.e.b, m.q, m.p, m.sockB]]
      .filter(([, id, , , sock]) => !sock && !plans[id]).map(([key, id, card, to]) => ({ m, key, id, card, to })));
    spreadJacks(loose.map(({ m, key, id, card, to }) => ({ ...m[key], id, cable: cable(m.e), w: card.w, h: card.h, to })))
      .forEach((at, i) => { const { m, key } = loose[i]; m[key] = { ...m[key], ...at }; });
    lines = met.map(({ e, p, q, ends, sockA, sockB, sa, sb }) => {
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
        const line = { ...e, x1: sa.cx, y1: sa.cy, x2: sb.cx, y2: sb.cy, lx, ly, dotA: !sockA, dotB: !sockB, jackA: !!sa.jack, jackB: !!sb.jack };
        const pts = way(e, { a: sockA && ends.a, b: sockB && ends.b }, sa, sb)
          || [{ x: sa.cx, y: sa.cy }, { x: sb.cx, y: sb.cy }];
        if (pts.length > 2) {
          const z = pts[pts.length - 1];
          const [long] = pieces(pts);
          Object.assign(line, { pts, x1: pts[0].x, y1: pts[0].y, x2: z.x, y2: z.y,
            lx: (long.x1 + long.x2) / 2, ly: (long.y1 + long.y2) / 2 });
        }
        return { ...line, d: pathD(pts), back: pathD([...pts].reverse()) };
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
    // a line around the cards can run along the edge of the map: keep its label inside
    const outside = [{ l: -1e5, r: 0, t: -1e5, b: 1e5 }, { l: mapEl.offsetWidth, r: 1e5, t: -1e5, b: 1e5 }];
    const placed = new Map();
    for (const { e, i } of order) {
      const size = { w: els[i].offsetWidth, h: els[i].offsetHeight };
      const at = e.pts ? placeOnWay(pieces(e.pts), size, [...obstacles, ...outside]) : placeLabel(e, { lx: e.lx, ly: e.ly }, size, obstacles);
      placed.set(e, at);
      obstacles.push({ l: at.lx - size.w / 2, r: at.lx + size.w / 2, t: at.ly - size.h / 2, b: at.ly + size.h / 2 });
    }
    lines = lines.map((e) => (placed.has(e) ? { ...e, ...placed.get(e) } : e));
  }

  // ---- wiring mode: cables hang and can be replugged (lib/wiring.js, CableLayer) ----
  // Drag a device, a plug or a port and drop it on a port or a card; or tap one, then the
  // other (also from the keyboard, and on a phone with a pan in between).
  // held.mode: 'plug' the parent's end of device `id` · 'own' the device's end of its uplink,
  // for another of its ports · 'new' a cable from the free `socket` of device `id` ·
  // 'link' the `end` of an extra `link`, now at device `id`
  let held = $state.raw(null); // {mode, id, socket?, rope, end, fixed, look, targets: Set}
  let hot = $state.raw(null); // where it would be plugged now: {id, socket?, wifi?, x, y}
  let out = $state(false); // pulled over empty space: letting go takes the cable out
  let landing = $state.raw(null); // dropped and being saved: {id, end, at}: the cable stays there; no `at`: it falls
  let bar = $state(); // WireBar
  let layer = $state(); // CableLayer
  let pointer = null; // {x, y} on the screen
  let grab = null; // {id: pointerId, sx, sy, touch, what, dragging}
  const SNAP = 26; // screen px around a port
  const REACH = 13; // screen px around a plug

  // the name of a line's cable
  const ropeOf = (e) => (e.extra ? `x|${e.a}|${e.b}|${e.kind}|${e.label || ''}` : e.b);
  // the lines drawn as hanging cables instead (Wi-Fi, internet and Tailscale stay lines)
  const hangs = (e) => wiring && (isTreeLink(e) || e.extra) && (e.kind || 'cable') === 'cable';
  const cables = $derived(!wiring ? [] : lines.filter((e) => hangs(e) && held?.rope !== ropeOf(e)
    && !(landing?.id === ropeOf(e) && !landing.at)).map((e) => ({
    id: ropeOf(e), a: landing?.id === ropeOf(e) && landing.end === 'a' ? landing.at : { x: e.x1, y: e.y1 },
    b: landing?.id === ropeOf(e) && landing.end === 'b' ? landing.at : { x: e.x2, y: e.y2 }, look: linkLook(e), off: isOff(e),
  })));

  function openWiring() {
    base = { sites: view.sites, parents: Object.fromEntries(Object.keys(nodes).map((id) => [id, parentOf(id)])) };
    wiring = true;
  }
  export function closeWiring() {
    drop();
    // also when closed by Escape: an old Undo must not come back with the next opening
    bar?.clear();
    wiring = false;
  }
  $effect(() => { if (wiring && !(canEdit && onwire)) closeWiring(); });
  // the device in hand changed or went away meanwhile
  $effect(() => { if (held && !nodes[held.id]) drop(); });

  function drop() {
    held = null;
    hot = null;
    out = false;
    grab = null;
  }

  const toMap = (x, y) => {
    const { mr, k } = mapScale();
    return { x: (x - mr.left) / k, y: (y - mr.top) / k };
  };
  const place = () => {
    const { mr, k } = mapScale();
    const w = wrapEl.getBoundingClientRect();
    return { k, x: mr.left - w.left, y: mr.top - w.top };
  };
  const freeEnd = () => (hot ? { x: hot.x, y: hot.y } : pointer ? toMap(pointer.x, pointer.y) : { ...held.fixed });

  const cableOf = (e, end = 'a') => (e.extra ? { mode: 'link', id: e[end], link: e, end, plug: true } : { mode: 'plug', id: e.b, plug: true });

  // what is under the pointer to be taken: a port, a plug nearby, a card; with a tap also a
  // cable anywhere along its way (dragging there moves the map). plug: the cable itself was
  // taken, not a card, so it can be pulled out
  function thingAt(target, x, y, tap = false) {
    const card = target?.closest?.('.node');
    const id = card && Object.keys(cardEls).find((c) => cardEls[c] === card);
    const key = target?.closest?.('[data-sock]')?.dataset.sock;
    const pl = id && plans[id];
    if (pl && key?.startsWith('lan-')) {
      const s = pl.lan[Number(key.slice(4)) - 1];
      if (s && !s.id) return { mode: 'new', id, socket: s.n };
      if (s?.up) return { mode: 'own', id, plug: true };
      const e = s?.extra != null && lines.find((l) => l.x === s.extra);
      if (e) return cableOf(e, e.a === id ? 'a' : 'b');
      if (s) return { mode: 'plug', id: s.id, plug: true };
    }
    if (pl && key === 'over') return { mode: 'plug', id: pl.over[0], plug: true };
    if (pl && key === 'wifi' && pl.wifi.length === 1) return { mode: 'plug', id: pl.wifi[0], plug: true };
    const p = toMap(x, y);
    const mine = lines.filter((e) => e.extra || (isTreeLink(e) && canPull(nodes[e.b])));
    const ends = mine.flatMap((e) => [{ x: e.x1, y: e.y1, e, end: 'a' }, { x: e.x2, y: e.y2, e, end: 'b' }]);
    const near = x == null ? null : nearest(ends, p.x, p.y, REACH / mapScale().k);
    if (near) return cableOf(near.e, near.end);
    if (id) return { mode: 'plug', id };
    if (!tap || x == null) return null;
    const rope = layer?.at(p.x, p.y, REACH / mapScale().k);
    const way = document.elementsFromPoint(x, y).find((el) => el.classList.contains('hit'));
    const e = mine.find((l) => ropeOf(l) === (rope || way?.dataset.line));
    if (!e) return null;
    return cableOf(e, Math.hypot(e.x1 - p.x, e.y1 - p.y) <= Math.hypot(e.x2 - p.x, e.y2 - p.y) ? 'a' : 'b');
  }

  function take(what) {
    const n = nodes[what.id];
    if (!n || landing) return false;
    const line = lines.find((e) => e.b === what.id && isTreeLink(e));
    const { mr, k } = mapScale();
    const boxOf = (el) => {
      const r = el.getBoundingClientRect();
      return { x: (r.left + r.width / 2 - mr.left) / k, y: (r.top + r.height / 2 - mr.top) / k, top: (r.top - mr.top) / k };
    };
    if (what.mode === 'new') {
      const el = cardEls[what.id].querySelector(`[data-sock="lan-${what.socket}"]`);
      held = { ...what, rope: '+', end: 'b', fixed: boxOf(el), look: plans[what.id].lan[what.socket - 1].sfp ? 'fiber' : 'cable',
        targets: pluggable(list, what.id) };
    } else if (what.mode === 'link') {
      const e = what.link;
      held = { ...what, rope: ropeOf(e), fixed: what.end === 'a' ? { x: e.x2, y: e.y2 } : { x: e.x1, y: e.y1 }, look: linkLook(e),
        targets: linkTargets(list, view.edges.filter((l) => l.extra), e, what.end) };
    } else if (!canPull(n)) {
      bar?.say('wire.not_this', { name: n.name });
      return false;
    } else if (what.mode === 'own') {
      if (!line) return false;
      held = { ...what, rope: n.id, end: 'b', fixed: { x: line.x1, y: line.y1 }, look: linkLook(line), targets: new Set([n.id]) };
    } else {
      const top = boxOf(cardEls[n.id]);
      held = { ...what, rope: n.id, end: 'a', fixed: line ? { x: line.x2, y: line.y2 } : { x: top.x, y: top.top },
        look: linkLook(line || n.link), targets: targetsFor(list, n.id) };
    }
    hot = null;
    out = false;
    hovered = null;
    bar?.clear();
    return true;
  }

  // where the cable in hand would be plugged: a free port nearby, else the card under the pointer
  function spotAt(x, y) {
    if (!held) return null;
    const { mr, k } = mapScale();
    const mid = (el) => {
      const r = el.getBoundingClientRect();
      return { x: (r.left + r.width / 2 - mr.left) / k, y: (r.top + r.height / 2 - mr.top) / k };
    };
    const p = toMap(x, y);
    const spots = [];
    if (held.mode === 'plug' || held.mode === 'own') {
      for (const id of held.targets) {
        const pl = plans[id];
        const el = cardEls[id];
        // an access point or a router without a port count still has its antenna
        if (!el || !(pl || hasWifi(nodes[id]))) continue;
        const r = el.getBoundingClientRect();
        if (x < r.left - SNAP || x > r.right + SNAP || y < r.top - SNAP || y > r.bottom + SNAP) continue;
        for (const s of el.querySelectorAll('[data-sock]')) {
          const key = s.dataset.sock;
          const n = key.startsWith('lan-') ? Number(key.slice(4)) : 0;
          const slot = n && pl?.lan[n - 1];
          const mine = slot?.id && slot.extra == null && (held.mode === 'own' ? slot.up : !slot.up && slot.id === held.id); // where it was: back
          if (slot && (!slot.id || mine)) spots.push({ id, socket: n, ...(mine ? { back: true } : {}), ...mid(s) });
          else if (key === 'wifi' && held.mode === 'plug') {
            const back = !!pl?.wifi.includes(held.id);
            // an antenna drawn on a switch (old Wi-Fi children) takes no new ones: connect() refuses
            if (back || hasWifi(nodes[id])) spots.push({ id, wifi: true, ...(back ? { back: true } : {}), ...mid(s) });
          }
        }
      }
    }
    const port = nearest(spots, p.x, p.y, SNAP / k);
    if (port || held.mode === 'own') return port;
    for (const id of held.targets) {
      const r = cardEls[id]?.getBoundingClientRect();
      if (r && x >= r.left && x <= r.right && y >= r.top && y <= r.bottom) return cardSpot(id, { ...p });
    }
    return null;
  }
  const cardSpot = (id, at) => ({ id, ...at, ...((held.mode === 'link' ? held.id : held.mode === 'plug' && nodes[held.id].parent) === id ? { back: true } : {}) });

  // empty space of the map, away from every card: a cable let go here is taken out
  function isClear(x, y) {
    const hits = (r, m) => x > r.left - m && x < r.right + m && y > r.top - m && y < r.bottom + m;
    return hits(wrapEl.getBoundingClientRect(), 0)
      && ![...wrapEl.querySelectorAll('.wirebar, .zoomctl')].some((el) => hits(el.getBoundingClientRect(), 0))
      && !Object.values(cardEls).some((el) => el && hits(el.getBoundingClientRect(), SNAP));
  }

  function seek() {
    const spot = pointer ? spotAt(pointer.x, pointer.y) : null;
    const same = (a, b) => a?.id === b?.id && a?.socket === b?.socket && a?.wifi === b?.wifi && a?.x === b?.x && a?.y === b?.y;
    if (!same(spot, hot)) hot = spot;
    out = !!(grab?.dragging && held?.plug && pointer && !spot && isClear(pointer.x, pointer.y));
  }

  // near the edge the map moves along, so a port outside the viewport can be reached
  function wireTick(dt) {
    if (!grab?.dragging || !pointer) return;
    const w = wrapEl.getBoundingClientRect();
    const { dx, dy } = edgePan(pointer.x - w.left, pointer.y - w.top, w.width, w.height, dt);
    if (!dx && !dy) return;
    nudge();
    setCam({ ...cam, x: cam.x + dx, y: cam.y + dy });
    seek();
  }

  async function plugIn(spot) {
    const h = held;
    if (!h) return;
    if (!spot || spot.back) return drop();
    const change = h.mode === 'link' ? { link: pure(h.link), end: h.end, to: spot.id } : h.mode === 'own' ? { id: h.id, own: spot.socket }
      : h.mode === 'new' ? { id: spot.id, to: { parent: h.id, socket: h.socket } }
        : { id: h.id, to: { parent: spot.id, socket: spot.socket || null, wifi: !!spot.wifi } };
    landing = { id: h.mode === 'new' ? change.id : h.rope, end: h.end, at: { x: spot.x, y: spot.y } };
    drop();
    await bar.run(change);
    landing = null;
  }

  const pure = ({ a, b, kind, label }) => ({ a, b, kind, label });
  const canUnplug = $derived(!!held && (held.mode === 'link' || (held.mode !== 'new' && !!nodes[held.id]?.parent)));

  async function pullOut() {
    const h = held;
    if (!canUnplug) return;
    landing = { id: h.rope };
    drop();
    await bar.run(h.mode === 'link' ? { link: pure(h.link) } : { id: h.id, unplug: true });
    landing = null;
  }

  // a tap or Enter: take, then plug in
  function wireTap(ev) {
    const key = ev.detail === 0; // Enter or Space on a card
    const r = ev.target.getBoundingClientRect?.();
    const [x, y] = key && r ? [r.left + r.width / 2, r.top + r.height / 2] : [ev.clientX, ev.clientY];
    if (!held) {
      const what = thingAt(ev.target, key ? null : x, y, !key);
      if (what && take(what)) {
        pointer = { x, y: y + (key ? 40 : 0) };
        layer?.wake();
      }
      return;
    }
    const id = key ? Object.keys(cardEls).find((c) => cardEls[c] === ev.target.closest?.('.node')) : null;
    const spot = key ? (held.targets.has(id) && held.mode !== 'own' ? cardSpot(id, toMap(x, y)) : null) : spotAt(x, y);
    // Enter on a card that cannot take it (dimmed, aria-disabled): say so, the cable stays in hand.
    // Without this the cable was let go and nothing told a keyboard or screen-reader user why.
    if (key && id && id !== held.id && !spot) {
      bar?.warn('wire.cant_here', { name: held.link ? `${nameOf(held.link.a)} – ${nameOf(held.link.b)}` : nameOf(held.id), to: nameOf(id) });
      return;
    }
    pointer = { x, y };
    if (spot || id === held.id || ev.target.closest?.('.node')) plugIn(spot); // beside the cards it stays in hand
  }

  // Escape closes one thing at a time. The cable in hand is put back first, before anybody
  // else hears the key (capture). Then the device drawer closes (Drawer.svelte listens on the
  // document, which comes before the window, and marks the key as used), then this mode.
  function wireKeyFirst(ev) {
    if (!wiring || !held || ev.key !== 'Escape') return;
    ev.preventDefault();
    ev.stopImmediatePropagation();
    drop();
  }
  function wireKey(ev) {
    if (!wiring || ev.key !== 'Escape' || ev.defaultPrevented) return;
    closeWiring();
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
  const OWN = '.grip, .tact, .newsite, .zoomctl, .wirebar, input, textarea, select, a';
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
    if (wiring && pointers.size === 1 && !held) {
      const what = thingAt(ev.target, ev.clientX, ev.clientY);
      if (what) grab = { id: ev.pointerId, sx: ev.clientX, sy: ev.clientY, touch: ev.pointerType === 'touch', what, dragging: false };
    }
    if (pointers.size === 2) {
      if (grab) drop(); // a pinch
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
    if (held && (!pointers.size || grab?.dragging)) {
      pointer = { x: ev.clientX, y: ev.clientY };
      seek();
    }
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
    if (grab?.id === ev.pointerId) {
      if (grab.dragging || !isDrag(p.cx - grab.sx, p.cy - grab.sy, grab.touch ? DRAG_PX_TOUCH : DRAG_PX)) return;
      swallow = true;
      try { wrapEl.setPointerCapture(ev.pointerId); } catch { /* released */ }
      if (take(grab.what)) {
        grab.dragging = true;
        pan = null;
        pointer = { x: ev.clientX, y: ev.clientY };
        seek();
        window.getSelection?.()?.removeAllRanges();
        return;
      }
      grab = null; // nothing to take here: the map moves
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
    if (grab?.id === ev.pointerId) {
      if (!grab.dragging) grab = null; // a tap: the click decides (wireTap)
      else if (ev.type === 'pointercancel') drop();
      else if (out) pullOut();
      else { grab = null; plugIn(hot); }
    }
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
    if (ev.target.closest?.('.zoomctl, .wirebar')) return;
    if (wiring) { if (!ev.target.closest?.(OWN)) wireTap(ev); return; }
    onmapclick?.();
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
    view; drawn; edgeKey; labelKey; widths; // re-measure on topology, Tailscale layer, label or box width changes
    tick().then(() => {
      if (ro && mapEl) { // the map can be gone by now (the page moved on)
        ro.disconnect();
        ro.observe(mapEl);
        for (const el of Object.values(cardEls)) if (el) ro.observe(el);
      }
      measure();
    });
  });

  onMount(() => {
    ro = new ResizeObserver(() => measure());
    if (mapEl) ro.observe(mapEl);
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
    if (wrapEl) portRo.observe(wrapEl);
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
    || (e.vpn && status?.[e.b]?.[e.kind]?.state === 'down');
  const edgeClass = (e) =>
    !lit ? '' : lit.edges.has(`${e.a}|${e.b}`) ? 'hl' : 'dim';

  // a small connector where lines meet a card edge (one per point, even when
  // several lines leave there); sockets and antennas are drawn on the card itself
  const dots = $derived.by(() => {
    const out = new Map();
    for (const e of lines) {
      for (const [on, x, y, jack] of [[e.dotA, e.x1, e.y1, e.jackA], [e.dotB, e.x2, e.y2, e.jackB]]) {
        if (!on) continue;
        const k = `${Math.round(x)},${Math.round(y)}`;
        const cls = edgeClass(e);
        const d = out.get(k);
        if (!d) out.set(k, { k, x, y, jack, kind: linkLook(e), cls, off: isOff(e) });
        else {
          if (cls === 'hl' || (cls === '' && d.cls === 'dim')) d.cls = cls;
          if (!isOff(e)) d.off = false;
        }
      }
    }
    return [...out.values()];
  });
</script>

<svelte:window onkeydowncapture={wireKeyFirst} onkeydown={wireKey} />

<!-- one RJ45 jack, the same size on every device: body, opening with the
     latch notch, contacts. Used = a plug in it (filled). -->
{#snippet rj45()}
  <svg viewBox="0 0 26 22" aria-hidden="true"><rect class="body" x="1" y="1" width="24" height="20" rx="2.5" /><path
    class="hole" d="M4.5 8.5h3v-3h11v3h3v9h-17z" /><path class="pins" d="M8 14.5h10" /></svg>
{/snippet}

<!-- an SFP slot: the same size, a flat cage with the two fibers of an LC plug -->
{#snippet sfp()}
  <svg viewBox="0 0 26 22" aria-hidden="true"><rect class="body" x="1" y="1" width="24" height="20" rx="2.5" /><path
    class="hole" d="M4 6.5h18v9h-18z" /><path class="cores" d="M9.5 11h.01M16.5 11h.01" /></svg>
{/snippet}

{#snippet socketRow(id, slots)}
  <span class="prow">
    {#each slots as x (x.n)}
      <span class="sock" class:used={!!x.id} class:up={x.up} class:fiber={x.id && linkLook(x.extra != null ? extras[x.extra] : nodes[x.up ? id : x.id]?.link) === 'fiber'}
        class:lit={x.id && (x.up ? sockLit(x.id, id) : sockLit(id, x.id) || (x.extra != null && sockLit(x.id, id)))}
        class:down={x.id && !x.up && status[x.id]?.state === 'down'} data-sock="lan-{x.n}"
        class:open={wiring && !x.id && (!held || (held.mode !== 'new' && held.targets.has(id)))}
        class:aim={hot?.id === id && hot.socket === x.n}
        title={(x.up ? t('map.port_up', { n: x.n, name: nameOf(x.id) })
          : x.id ? t('map.port', { n: x.n, name: nameOf(x.id) }) : t('map.port_free', { n: x.n })) + (x.sfp ? ' · SFP' : '')}
        >{#if x.sfp}{@render sfp()}{:else}{@render rj45()}{/if}</span>
    {/each}
  </span>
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
      {#if siteTraffic(site.levels.flat(), nodes, status)}
        <span class="ttraffic">{t('link.traffic')} <b>{trafficText(siteTraffic(site.levels.flat(), nodes, status))}</b></span>
      {/if}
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
          {@const blocks = socketBlocks(lanDown)}
          <button
            type="button"
            class="node"
            class:hub={n.hub}
            class:ts-node={n.type === 'tailscale'}
            class:pg-node={n.type === 'pangolin'}
            class:dim={neighbours && !neighbours.has(id)}
            class:hl={hovered === id}
            class:off={off(id)}
            class:aim={held && hot?.id === id && !hot.back}
            class:cant={held && held.id !== id && !held.targets.has(id)}
            class:inhand={held?.id === id}
            aria-pressed={wiring ? held?.id === id : null}
            aria-disabled={held && held.id !== id && !held.targets.has(id) ? 'true' : null}
            class:ported={!!pl}
            class:ontop={onTop(id)}
            style:--prows={pl ? Math.max(1, blocks.rows) : null}
            bind:this={cardEls[id]}
            onmouseenter={() => { if (!held) hovered = id; }}
            onmouseleave={() => (hovered = null)}
            onfocus={() => { if (!held) hovered = id; }}
            onblur={() => (hovered = null)}
            onclick={() => { if (!wiring) onselect?.(id); }}
          >
            <span class="ic">{@html NODE_ICONS[n.type] || NODE_ICONS.other}</span>
            <span class="nm">{n.name}</span>
            {#if n.dhcp}<span class="role" title={t('drawer.dhcp')}>DHCP</span>{/if}
            {#if mesh[id]}<span class="role mesh" class:main={mesh[id] === 'main'} title={t(`drawer.mesh_${mesh[id]}`)}>{t('map.mesh')}</span>{/if}
            {#if n.meta}<span class="meta">{n.meta}</span>{/if}
            <span class="live">{statusText(s)}</span>
            {#if cardTraffic(n, status)}<span class="tfc">{#each trafficParts(cardTraffic(n, status)) as part (part[0])}<span>{part}</span>{/each}</span>{/if}
            {#if s?.tailscale && n.monitor?.type !== 'tailscale' && s.reason !== 'this_host'}
              <span class="vpn"><span class="vdot {s.tailscale.state}"></span>Tailscale · {statusText(s.tailscale)}</span>
            {/if}
            {#if s?.pangolin?.state}
              <span class="vpn pg"><span class="vdot {s.pangolin.state}"></span>Pangolin · {statusText(s.pangolin)}</span>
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
            {#if pl || (wiring && hasWifi(n))}
              <!-- while wiring every access point and router shows its antenna, also one with no
                   Wi-Fi device yet or without a port count: it is where a cable is turned into Wi-Fi -->
              <span class="ports" class:lone={!pl} aria-hidden="true">
                {#if pl && blocks.rows}
                  <span class="pblocks" class:stacked={blocks.stacked}>
                    {#each [blocks.rj45, blocks.sfp].filter((b) => b.length) as block, b (b)}
                      <span class="prows">
                        {#each block as [from, to] (from)}{@render socketRow(id, lanDown.slice(from, to))}{/each}
                      </span>
                    {/each}
                  </span>
                {/if}
                {#if pl?.over.length}
                  <span class="pover" data-sock="over"
                    title={t('map.ports_over_title', { names: pl.over.map(nameOf).join(', ') })}>+{pl.over.length}</span>
                {/if}
                {#if pl?.wifi.length || (wiring && hasWifi(n))}
                  <span class="antenna" class:lit={pl?.wifi.some((c) => sockLit(id, c)) || (hot?.wifi && hot.id === id)} data-sock="wifi"
                    class:open={wiring && hasWifi(n) && (!held || (held.mode === 'plug' && held.targets.has(id)))}
                    title={pl?.wifi.length ? t('map.antenna', { names: pl.wifi.map(nameOf).join(', ') }) : t('map.antenna_free')}>{@html LINK_ICONS.wifi}</span>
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
<div class="wrap" class:panning class:wiring class:held={!!held} bind:this={wrapEl} tabindex="0" role="region"
  aria-label={t('map.region')} aria-roledescription={t('map.region_role')}
  onpointerdown={onpointerdown} onpointermove={onpointermove} onpointerup={onpointerup} onpointercancel={onpointerup}
  onclickcapture={onclickcapture} onclick={onclick} onkeydown={onkeydown} onfocusin={onfocusin}>
  <div class="map" class:ready class:moving class:smooth bind:this={mapEl}
    style:transform="translate({Math.round(cam.x)}px, {Math.round(cam.y)}px) scale({cam.k})">
    <svg class="edges" width={size.w} height={size.h} viewBox="0 0 {size.w} {size.h}" aria-hidden="true">
      {#each lines as e, i (e.a + '|' + e.b + '|' + i)}
        {@const look = linkLook(e)}
        {#if !hangs(e)}
        <path class="edge {look} {edgeClass(e)}" class:off={isOff(e)} d={e.d} />
        {#if look === 'fiber'}
          <!-- the dark core makes it a double line: fiber differs from copper without the color too -->
          <path class="core {edgeClass(e)}" d={e.d} />
        {/if}
        {#if wiring && !e.vpn}<path class="hit" data-line={ropeOf(e)} d={e.d} />{/if}
        {/if}
      {/each}
      <!-- data flowing inside active links: downlink (parent → device) yellow,
           uplink ochre; faster links flow faster -->
      {#each lines.filter((e) => !wiring && isActive(e, status)) as e, i (e.a + '|' + e.b + '|' + i)}
        <g class="flow {edgeClass(e)}" style="--dur:{flowSeconds(liveEdge.get(`${e.a}|${e.b}`) || e)}s">
          <path class="down" d={e.d} />
          <path class="up" d={e.back} />
        </g>
      {/each}
    </svg>
    <div class="labels" class:gone={wiring} aria-hidden="true">
      {#each lines.filter((e) => e.label) as e, i (e.a + '|' + e.b + '|' + i)}
        <span class="elabel {edgeClass(e)}" style="left:{e.lx}px; top:{e.ly}px">
          <span class="licon k-{linkLook(e)}">{@html LINK_ICONS[linkLook(e)] || ''}</span>{e.label}
        </span>
      {/each}
    </div>
    <svg class="anchors" width={size.w} height={size.h} viewBox="0 0 {size.w} {size.h}" aria-hidden="true">
      {#each dots.filter((d) => !d.jack && !wiring) as d (d.k)}
        <circle class="adot {d.kind} {d.cls}" class:off={d.off} cx={d.x} cy={d.y} r="3.2" />
      {/each}
    </svg>
    <div class="jacks" aria-hidden="true">
      {#each dots.filter((d) => d.jack) as d (d.k)}
        <span class="sock used jack {d.cls}" class:fiber={d.kind === 'fiber'} class:lit={d.cls === 'hl'} class:off={d.off}
          style="left:{d.x}px; top:{d.y}px">{#if d.kind === 'fiber'}{@render sfp()}{:else}{@render rj45()}{/if}</span>
      {/each}
    </div>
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
  {#if wiring}
    <CableLayer bind:this={layer} {cables} {cam} {place} free={freeEnd} ontick={wireTick}
      held={held && { id: held.rope, end: held.end, fixed: held.fixed, look: held.look }} />
  {/if}
  {#if canEdit && onwire}
    <WireBar bind:this={bar} on={wiring} {onwire} held={held && { mode: held.mode, n: held.socket, out,
      name: held.link ? `${nameOf(held.link.a)} – ${nameOf(held.link.b)}` : nameOf(held.id) }}
      onunplug={canUnplug ? pullOut : null} onopen={openWiring} onclose={closeWiring} oncancel={drop} />
  {/if}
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

  /* wiring mode: everything can be taken, free ports shine, what does not fit is dimmed */
  .wrap.wiring .node { cursor: grab; }
  .wrap.held, .wrap.held .node { cursor: grabbing; }
  .node.cant { opacity: 0.35; }
  .node.aim { border-color: var(--accent); box-shadow: 0 0 0 2px var(--accent); }
  .node.inhand { border-color: var(--accent); border-style: dashed; }
  .sock.open { --c: var(--green); }
  .antenna.open { border-color: var(--green); color: var(--green); }
  .sock.aim { box-shadow: 0 0 0 2.5px var(--accent), 0 0 10px 2px var(--accent); }
  .labels.gone { visibility: hidden; }
  /* a line that does not hang: a wider strip to tap (thingAt asks for it by position) */
  .hit { fill: none; stroke: transparent; stroke-width: 16; pointer-events: stroke; }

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
  .ttraffic { font-size: 10.5px; color: var(--muted); white-space: nowrap; font-variant-numeric: tabular-nums; }
  .ttraffic b { font-weight: 600; color: var(--text); }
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
  .tfc { font-size: 10px; margin-top: 2px; color: var(--text); display: flex; flex-wrap: wrap; gap: 0 8px; font-variant-numeric: tabular-nums; }
  .tfc span { white-space: nowrap; }
  .vpn { font-size: 10px; margin-top: 2px; color: var(--ts); display: flex; align-items: baseline; gap: 4px; line-height: 1.3; }
  .vpn.pg { color: var(--pg); }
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
  /* a NAS: the ports are on the top edge, further rows below the first */
  .node.ported.ontop { padding-top: calc(11px + (var(--prows, 1) - 1) * 14px); padding-bottom: 11px; }
  .ontop .ports { top: -6px; bottom: auto; align-items: flex-start; }
  .ontop .prows { flex-direction: column; }
  .ontop .pblocks { align-items: flex-start; }
  .ontop .pblocks.stacked { flex-direction: column; }
  .pinfo { font-size: 9.5px; color: var(--muted); margin-top: 3px; letter-spacing: 0.01em; }
  .pinfo.over { color: var(--red); }
  .ports {
    position: absolute; left: 6px; right: 6px; bottom: -6px; display: flex; align-items: flex-end;
    justify-content: center; gap: 5px; pointer-events: auto;
  }
  /* only the antenna, on a card without ports: in the corner, away from where the cables leave */
  .ports.lone { justify-content: flex-end; }
  /* first row (lowest port numbers, filled first) on the edge, where the lines arrive */
  .prows { display: flex; flex-direction: column-reverse; gap: 3px; flex: none; }
  .pblocks { display: flex; gap: 5px; align-items: flex-end; flex: none; }
  .pblocks.stacked { flex-direction: column-reverse; align-items: flex-start; gap: 3px; }
  .prow { display: flex; gap: 2px; justify-content: flex-start; }
  .sock { flex: none; width: 13px; height: 11px; border-radius: 2px; transition: box-shadow 0.15s; --c: rgba(255, 255, 255, 0.4); }
  .sock :global(svg) { width: 100%; height: 100%; display: block; overflow: visible; }
  .sock :global(.body) { fill: var(--bg); stroke: var(--c); stroke-width: 2; }
  .sock :global(.hole) { fill: #05080c; stroke: var(--c); stroke-width: 1.3; stroke-linejoin: round; }
  .sock :global(.pins) { stroke: var(--c); stroke-width: 2.6; stroke-dasharray: 1.1 1.1; }
  .sock :global(.cores) { stroke: var(--c); stroke-width: 4; stroke-linecap: round; }
  .sock.used { --c: var(--cable); }
  .sock.used :global(.cores) { stroke: rgba(0, 0, 0, 0.45); }
  .sock.used :global(.hole) { fill: var(--cable); }
  .sock.used :global(.pins) { stroke: rgba(0, 0, 0, 0.45); }
  .sock.used.fiber { --c: var(--fiber); }
  .sock.used.fiber :global(.hole) { fill: var(--fiber); }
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
  /* on the card's top edge, left of where a line or a WAN socket meets it */
  .role {
    position: absolute; left: 10px; top: -7px; padding: 0 5px; border: 1px solid var(--accent); border-radius: 7px;
    background: var(--bg); color: var(--accent); font-size: 8.5px; font-weight: 700; line-height: 12px; letter-spacing: 0.04em;
  }
  /* right of the WAN socket, so a router can be both; filled = the main router of the mesh */
  .role.mesh { left: auto; right: 14px; border-color: var(--mesh); color: var(--mesh); }
  .role.mesh.main { background: var(--mesh); color: var(--bg); }
  .node.off > :not(.sdot, .alertmark) { opacity: 0.45; filter: grayscale(1); transition: opacity 0.15s, filter 0.15s; }
  .node.off .sdot { opacity: 0.7; }
  .node.off:hover, .node.off:focus-visible, .node.off.hl { background: var(--panel); border-color: var(--accent); }
  .node.off:hover > *, .node.off:focus-visible > *, .node.off.hl > * { opacity: 1; filter: none; }
  .node.hl { border-color: var(--accent); box-shadow: 0 0 0 2px rgba(74, 168, 255, 0.28); }
  .node.hub { border-color: rgba(74, 168, 255, 0.4); }
  .node.ts-node { border-style: dashed; border-color: rgba(179, 107, 255, 0.55); background: rgba(179, 107, 255, 0.08); }
  .node.ts-node .ic { color: var(--ts); }
  .node.pg-node { border-style: dashed; border-color: rgba(255, 154, 98, 0.55); background: rgba(255, 154, 98, 0.07); }
  .node.pg-node .ic { color: var(--pg); }

  .edges { position: absolute; inset: 0; z-index: 1; pointer-events: none; }
  /* not `d`: the line would trail behind its cards (and a fiber line's core behind its outline) */
  .edge { fill: none; stroke-width: 2.2; opacity: 0.72; transition: opacity 0.15s, stroke-width 0.15s; }
  .edge.cable { stroke: var(--cable); }
  .edge.fiber { stroke: var(--fiber); stroke-width: 4.6; }
  .core { fill: none; stroke: var(--bg); stroke-width: 2; transition: opacity 0.15s, stroke-width 0.15s; }
  .core.dim { opacity: 0.1; } .core.hl { stroke-width: 2.6; }
  .edge.wifi { stroke: var(--wifi); stroke-dasharray: 7 5; }
  .edge.mesh { stroke: var(--mesh); stroke-dasharray: 14 4 3 4; stroke-width: 2.8; }
  .edge.internet { stroke: var(--net); stroke-dasharray: 2 5; stroke-width: 3; }
  .edge.virtual { stroke: var(--virt); stroke-dasharray: 3 4; stroke-width: 2; }
  .edge.pangolin { stroke: var(--pg); stroke-dasharray: 9 6; opacity: 0.55; }
  .edge.tailscale { stroke: var(--ts); stroke-dasharray: 9 6; opacity: 0.55; }
  .edge.off { opacity: 0.22; }
  .edge.dim { opacity: 0.1; } .edge.hl { opacity: 1; stroke-width: 3.4; } .edge.fiber.hl { stroke-width: 5.6; }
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
  .anchors, .jacks { position: absolute; inset: 0; z-index: 3; pointer-events: none; }
  /* the port of a device without a port count, where its cable ends */
  .jack { position: absolute; transform: translate(-50%, -50%); }
  .jack.off { opacity: 0.5; } .jack.dim { opacity: 0.15; }
  .adot { fill: var(--bg); stroke-width: 1.6; stroke: var(--cable); transition: opacity 0.15s; }
  .adot.fiber { stroke: var(--fiber); }
  .adot.wifi { stroke: var(--wifi); } .adot.mesh { stroke: var(--mesh); } .adot.internet { stroke: var(--net); } .adot.tailscale { stroke: var(--ts); } .adot.virtual { stroke: var(--virt); } .adot.pangolin { stroke: var(--pg); }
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
