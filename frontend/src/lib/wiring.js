// Plugging cables on the map (the wiring mode of TopologyMap): what may be pulled, where it
// fits, and the config after it. Pure functions, tested with `npm test`; the map draws the
// cables (rope.js), App saves the config whole, like a rename.

import { descendants, siteOf } from './editing.js';
import { canMesh, linkLook } from './links.js';
import { portPlan } from './sockets.js';

const byId = (nodes, id) => nodes.find((n) => n.id === id);
const kindOf = (n) => n?.link?.kind || 'cable';

/** Drawn for a service, not a device with sockets: nothing is plugged into it. */
const isLayer = (n) => n.type === 'tailscale' || n.type === 'pangolin';

/** Can the cable (or Wi-Fi) of this device be taken and led elsewhere? A virtual machine has none. */
export const canPull = (n) => !!n && n.type !== 'internet' && !isLayer(n) && !['tailscale', 'virtual'].includes(kindOf(n));

/** Wi-Fi comes from an access point or a router: only they have an antenna to plug into. */
export const hasWifi = (n) => n?.type === 'ap' || n?.type === 'router';

/** The devices `id` can be connected to: not itself, not what hangs behind it, not the Tailscale group or Pangolin. */
export function targetsFor(nodes, id) {
  const behind = descendants(nodes, id);
  return new Set(nodes.filter((n) => !isLayer(n) && !behind.has(n.id)).map((n) => n.id));
}

/** The devices that can be plugged into `parent` (a cable pulled from its free port). */
export const pluggable = (nodes, parent) =>
  new Set(nodes.filter((n) => canPull(n) && targetsFor(nodes, n.id).has(parent)).map((n) => n.id));

const linkOf = (n, link) => {
  const { link: _l, ...rest } = n;
  return Object.keys(link).length ? { ...rest, link } : rest;
};
const without = (o, ...keys) => Object.fromEntries(Object.entries(o || {}).filter(([k]) => !keys.includes(k)));

/**
 * Where every cable of these devices is now: {parent: plan}. With the extra cables
 * (config.links) in the ports they are drawn in: such a port is not free to plug into.
 */
const plansOf = (nodes, ids, links) => Object.fromEntries(ids.filter(Boolean).map((id) => [id, portPlan(byId(nodes, id), nodes, links)]));

/**
 * The other cables stay where they were. Ports without a number in the config are filled in
 * order, so taking one cable out would shift the rest, which nobody did with their hands:
 * a cable that would move gets the port it was drawn in.
 *
 * - Pinning one cable can push the next (a fiber cable off its SFP slot when a copper one
 *   is pinned beside it), so this is repeated until nothing moves; every pass pins at least
 *   one more cable, the limit is only a guard.
 * - Only a `cable` child can be pinned (backend/schema.py: `socket_not_cable`). A child on an
 *   `internet` link (a second router behind an ONT) takes the first free port as before.
 * - Extra cables have no port number in the config either: they are left out.
 */
function keepOthers(nodes, before, moved) {
  let out = nodes;
  for (let pass = 0, again = true; again && pass <= nodes.length; pass++) {
    again = false;
    for (const [pid, plan] of Object.entries(before)) {
      if (!plan) continue;
      const now = portPlan(byId(out, pid), out);
      if (!now) continue;
      const stay = plan.lan.filter((x) => x.id && x.extra == null && (x.up ? pid : x.id) !== moved && now.lan[x.n - 1]?.id !== x.id
        && (x.up || kindOf(byId(out, x.id)) === 'cable'));
      for (const x of stay) {
        const id = x.up ? pid : x.id;
        const key = x.up ? 'uplink_socket' : 'socket';
        out = out.map((n) => (n.id === id ? { ...n, link: { ...n.link, kind: kindOf(n), [key]: x.n } } : n));
        again = true;
      }
    }
  }
  return out;
}

/** Only the devices whose place changed, as they were (for `undo`). */
const changedFrom = (old, now) => old.filter((n) => {
  const m = byId(now, n.id);
  return JSON.stringify([n.parent, n.site, n.link]) !== JSON.stringify([m.parent, m.site, m.link]);
}).map(({ id, parent, site, link }) => ({ id, parent, site, link }));

/**
 * Connect device `id` to `to`: {parent, socket?, wifi?}.
 * - `socket`: that port, by cable: fiber in an SFP slot, copper in an RJ45 port. `wifi`: the
 *   antenna (an access point or a router). Neither (dropped on the card): the link stays what
 *   it was and a cable takes a free port by itself; Wi-Fi dropped on a device without Wi-Fi
 *   (a switch, a NAS) becomes a cable.
 * - The device stays in its location; what hangs behind it goes along.
 * - What belonged to the old end goes: the port number, the SNMP port name.
 * → {config, before} or null when it cannot be done or nothing changes.
 */
export function connect(config, id, { parent, socket = null, wifi = false }) {
  const nodes = config?.nodes || [];
  const n = byId(nodes, id);
  const p = byId(nodes, parent);
  if (!canPull(n) || !p || !targetsFor(nodes, id).has(parent) || (wifi && !hasWifi(p))) return null;
  const before = plansOf(nodes, [...new Set([n.parent, parent, id])], config.links);
  const place = socket ? before[parent]?.lan[socket - 1] : null;
  if (socket) {
    // taken by another cable, or by an extra one (also one that leads to this very device)
    if (!place || (place.id && (place.id !== id || place.up || place.extra != null))) return null;
  } else if (!wifi && n.parent === parent) return null;

  let kind = wifi ? 'wifi' : socket ? 'cable' : kindOf(n);
  if (kind === 'wifi' && !hasWifi(p)) kind = 'cable';
  if (p.type === 'internet') kind = 'internet';
  else if (kind === 'internet') kind = 'cable';
  const old = byId(nodes, n.parent);
  // what the cable is made of follows the port it was put into; on a card it stays what it was
  let link = without(n.link, 'socket', ...(kind === 'cable' && !socket ? [] : ['medium']), ...(kind === 'wifi' ? ['uplink_socket'] : []),
    ...(canMesh(n.type, { kind }) ? [] : ['mesh']),
    // link.port names a port of the old parent, unless the device itself is the one read over SNMP
    ...(n.parent !== parent && !(n.snmp && !old?.snmp) ? ['port'] : []));
  link = { ...link, kind, ...(socket ? { socket } : {}), ...(place?.sfp ? { medium: 'fiber' } : {}) };
  if (kind === 'cable' && !socket && before[parent]?.lan.some((x) => x.extra != null)) {
    // The backend fills ports without counting the extra cables, so by itself this cable would
    // go into a port where an extra one is drawn: it gets a port that is free on the map.
    const left = before[parent].lan.filter((x) => !x.id);
    const free = left.find((x) => !!x.sfp === (linkLook(link) === 'fiber')) || left[0];
    if (free) link.socket = free.n;
  }

  const home = siteOf(nodes, id);
  const moved = linkOf({ ...without(n, 'site'), parent }, link);
  if (siteOf(nodes, parent) !== home) moved.site = home;
  let out = nodes.map((x) => (x.id === id ? moved : x));
  out = keepOthers(out, before, id);
  const was = changedFrom(nodes, out);
  return was.length ? { config: { ...config, nodes: out }, before: was } : null;
}

/** The device's own end of its uplink into another of its ports. Same result as `connect`. */
export function connectOwn(config, id, socket) {
  const nodes = config?.nodes || [];
  const n = byId(nodes, id);
  const plan = n && portPlan(n, nodes, config.links);
  // only a cable has an end to put into a port (a Wi-Fi uplink with a port number is refused)
  if (!plan || !n.parent || !['cable', 'internet'].includes(kindOf(n)) || !plan.lan[socket - 1] || plan.lan[socket - 1].id) return null;
  let out = nodes.map((x) => (x.id === id ? { ...x, link: { ...x.link, kind: kindOf(x), uplink_socket: socket } } : x));
  // the port it left would be filled by the next cable: keep them
  const before = { [id]: { ...plan, lan: plan.lan.filter((x) => !x.up) } };
  out = keepOthers(out, before, id);
  return { config: { ...config, nodes: out }, before: changedFrom(nodes, out) };
}

/** Move a device (with what hangs behind it) to the location of the device it is plugged into. */
export function joinSite(config, id) {
  const nodes = config?.nodes || [];
  const n = byId(nodes, id);
  if (!n?.parent || !n.site || siteOf(nodes, n.parent) === n.site) return null;
  const out = nodes.map((x) => (x.id === id ? without(x, 'site') : x));
  return { config: { ...config, nodes: out }, before: changedFrom(nodes, out) };
}

/** Take the cable (or Wi-Fi) of a device out. It stays in its location, connected to nothing. */
export function unplug(config, id) {
  const nodes = config?.nodes || [];
  const n = byId(nodes, id);
  if (!canPull(n) || !n.parent) return null;
  const before = plansOf(nodes, [n.parent, id], config.links);
  const moved = { ...without(n, 'parent', 'link'), site: siteOf(nodes, id) };
  const out = keepOthers(nodes.map((x) => (x.id === id ? moved : x)), before, id);
  return { config: { ...config, nodes: out }, before: changedFrom(nodes, out) };
}

// ---- extra links (config.links): lines beside the tree, e.g. a second cable to a NAS

const sameLink = (x, y) => x.a === y.a && x.b === y.b && (x.kind || 'cable') === (y.kind || 'cable') && (x.label || '') === (y.label || '');

/** Where the `end` ('a' | 'b') of an extra link can be led: devices not connected to its other end yet. */
export function linkTargets(nodes, links, link, end) {
  const other = link[end === 'a' ? 'b' : 'a'];
  const met = new Set([other]);
  for (const n of nodes) {
    if (n.parent === other) met.add(n.id);
    if (n.id === other && n.parent) met.add(n.parent);
  }
  for (const l of links) {
    if (l.a === other) met.add(l.b);
    if (l.b === other) met.add(l.a);
  }
  met.delete(link[end]); // where it is now: back
  return new Set(nodes.filter((n) => !isLayer(n) && !met.has(n.id)).map((n) => n.id));
}

/** Lead the `end` of an extra link to device `to`, or remove the link (`to` null). */
export function changeLink(config, link, end = null, to = null) {
  const links = config?.links || [];
  const i = links.findIndex((l) => sameLink(l, link));
  if (i < 0 || (to && (links[i][end] === to || !linkTargets(config.nodes, links, links[i], end).has(to)))) return null;
  const now = to ? { ...links[i], [end]: to } : null;
  const out = links.flatMap((l, k) => (k !== i ? [l] : now ? [now] : []));
  return { config: { ...config, links: out }, before: [{ extra: links[i], at: i, now }] };
}

/**
 * The rows of the map while cables are being plugged: every device keeps the place it had when
 * the mode was opened (`base`: {sites, parents}), whatever it is plugged into. Only a device
 * that went to another location is placed anew, below its parent.
 * → {sites, parents}; parents: whose child a card is drawn as.
 */
export function keepPlaces(base, sites, parentOf) {
  const was = new Map(base.sites.flatMap((s) => s.levels.flat().map((id) => [id, s.id])));
  const parents = {};
  const out = sites.map((s) => {
    const here = new Set(s.levels.flat());
    const rows = (base.sites.find((b) => b.id === s.id)?.levels || []).map((r) => r.filter((id) => here.has(id)));
    s.levels.forEach((row, i) => row.forEach((id) => {
      const stays = was.get(id) === s.id;
      parents[id] = stays ? base.parents[id] : parentOf(id);
      if (stays) return;
      const p = rows.findIndex((r) => r.includes(parents[id]));
      (rows[p >= 0 ? p + 1 : Math.min(i, rows.length)] ||= []).push(id);
    }));
    return { ...s, levels: rows.filter((r) => r.length) };
  });
  return { sites: out, parents };
}

/** Put the devices back where they were; anything else changed since then stays. */
export function putBack(config, before) {
  const was = before.find((x) => x.extra);
  if (was) {
    const links = [...(config?.links || [])];
    const i = was.now ? links.findIndex((l) => sameLink(l, was.now)) : Math.min(was.at, links.length);
    const ends = [was.extra.a, was.extra.b].every((id) => byId(config?.nodes || [], id));
    if (i < 0 || !ends) return null;
    links.splice(i, was.now ? 1 : 0, was.extra);
    return { config: { ...config, links }, before: [] };
  }
  const nodes = config?.nodes || [];
  const old = new Map(before.map((x) => [x.id, x]));
  if (before.some((x) => !byId(nodes, x.id) || (x.parent && !byId(nodes, x.parent)))) return null;
  const out = nodes.map((n) => {
    const o = old.get(n.id);
    if (!o) return n;
    const back = without(n, 'parent', 'site', 'link');
    for (const k of ['parent', 'site', 'link']) if (o[k]) back[k] = o[k];
    return back;
  });
  return { config: { ...config, nodes: out }, before: changedFrom(nodes, out) };
}

/** The nearest of `spots` [{x, y, …}] within `radius` of a point, or null (the magnet of a port). */
export function nearest(spots, x, y, radius) {
  let best = null;
  let dist = radius;
  for (const s of spots) {
    const d = Math.hypot(s.x - x, s.y - y);
    if (d < dist) { dist = d; best = s; }
  }
  return best;
}

/** How far to move the map in one frame when a dragged cable is near the edge of the viewport. */
export function edgePan(x, y, w, h, dt, zone = 44, speed = 700) {
  const pull = (v, size) => {
    if (v < zone) return Math.min(1, (zone - v) / zone);
    if (v > size - zone) return -Math.min(1, (v - (size - zone)) / zone);
    return 0;
  };
  return { dx: pull(x, w) * speed * dt, dy: pull(y, h) * speed * dt };
}
