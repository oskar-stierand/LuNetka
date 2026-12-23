// Settings → Devices as location cards: what each card says about its location
// (pure functions, tested with `npm test`). Works on the Settings draft (config
// nodes, unsaved changes included) plus the latest /api/status.
import { stateOf } from './absence.js';
import { siteOf } from './editing.js';
import { linkParts } from './linkspeed.js';
import { portPlan } from './sockets.js';
import { formatMac } from './mac.js';
import { speedMbit } from './flow.js';

const PRIVATE = [[10, 0, 8], [172, 16, 12], [192, 168, 16]];

function ipv4(address) {
  const m = String(address ?? '').trim().match(/^(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})$/);
  if (!m) return null;
  const parts = m.slice(1).map(Number);
  return parts.every((x) => x <= 255) ? parts : null;
}

const inNet = (ip, [a, b, bits]) => {
  const n = (ip[0] << 24 >>> 0) + (ip[1] << 16);
  const base = (a << 24 >>> 0) + (b << 16);
  const mask = bits === 8 ? 0xff000000 : bits === 12 ? 0xfff00000 : 0xffff0000;
  return ((n & mask) >>> 0) === ((base & mask) >>> 0);
};
const isPrivate = (ip) => !!ip && PRIVATE.some((net) => inNet(ip, net));

/** Ids of Tailscale nodes and everything below them (backend tailnet.tailnet_group). */
export function tailnetGroup(nodes) {
  const out = new Set(nodes.filter((n) => n.type === 'tailscale').map((n) => n.id));
  let grew = true;
  while (grew) {
    grew = false;
    for (const n of nodes) if (n.parent && out.has(n.parent) && !out.has(n.id)) { out.add(n.id); grew = true; }
  }
  return out;
}

/** A location that is the Tailscale group (it holds a Tailscale node). */
export const isTailnetSite = (nodes, siteId) =>
  nodes.some((n) => n.type === 'tailscale' && siteOf(nodes, n.id) === siteId);

/** The nodes of a location, as a tree in config order: [{node, depth}].
 *  A node whose parent is in another location starts a tree here. */
export function siteTree(nodes, siteId) {
  const here = nodes.filter((n) => siteOf(nodes, n.id) === siteId);
  const ids = new Set(here.map((n) => n.id));
  const kids = new Map();
  for (const n of here) {
    const p = n.parent && ids.has(n.parent) && n.parent !== n.id ? n.parent : '';
    if (!kids.has(p)) kids.set(p, []);
    kids.get(p).push(n);
  }
  const out = [];
  const seen = new Set();
  const walk = (n, depth) => {
    if (seen.has(n.id)) return;
    seen.add(n.id);
    out.push({ node: n, depth });
    for (const c of kids.get(n.id) || []) walk(c, depth + 1);
  };
  for (const r of kids.get('') || []) walk(r, 0);
  for (const n of here) walk(n, 0); // a parent cycle: still listed
  return out;
}

/** The /24 networks the location's devices are in (private IPv4 addresses, not
 *  the Tailscale group): ['192.168.0.0/24', …], sorted. */
export function siteSubnets(nodes, siteId) {
  const group = tailnetGroup(nodes);
  const nets = new Set();
  for (const n of nodes) {
    if (group.has(n.id) || siteOf(nodes, n.id) !== siteId) continue;
    const ip = ipv4(n.address);
    if (isPrivate(ip)) nets.add(`${ip[0]}.${ip[1]}.${ip[2]}.0/24`);
  }
  return [...nets].sort((a, b) => {
    const x = ipv4(a.split('/')[0]), y = ipv4(b.split('/')[0]);
    return x[0] - y[0] || x[1] - y[1] || x[2] - y[2];
  });
}

/** Device counts by state: a device without a check is "untracked", anything
 *  not online or down (pending, unknown, away from the site) is "unknown"; a phone that
 *  left the network is "absent". */
export function stateCounts(list, status) {
  const c = { total: list.length, online: 0, down: 0, unknown: 0, absent: 0, untracked: 0 };
  for (const n of list) {
    if (!n.monitor) { c.untracked++; continue; }
    const s = stateOf(status?.[n.id]);
    if (s === 'online') c.online++;
    else if (s === 'down') c.down++;
    else if (s === 'absent') c.absent++;
    else c.unknown++;
  }
  return c;
}

/**
 * Everything a location card shows.
 * generic: names of an internet node that say nothing about the provider ("Internet").
 * → {count, internet: {id, isp, down, up, capacity} | null, subnets, ports: {used, total} | null,
 *    lastCheck (unix s) | null, tailnet, away}
 */
export function siteSummary(siteId, nodes, status = {}, generic = []) {
  const list = nodes.filter((n) => siteOf(nodes, n.id) === siteId);
  const tailnet = isTailnetSite(nodes, siteId);
  const plain = new Set(['internet', ...generic.map((g) => String(g).trim().toLowerCase())]);

  // the internet: the location's internet node and what hangs off it (router / 5G modem)
  let internet = null;
  const net = list.find((n) => n.type === 'internet');
  if (net) {
    const up = list.find((n) => n.parent === net.id) || null;
    const link = up ? status?.[up.id]?.link : null;
    const p = up ? linkParts({ label: up.link?.label }, link) : null;
    const name = String(net.name || '').trim();
    const isp = [plain.has(name.toLowerCase()) ? '' : name, net.meta || ''].filter(Boolean).join(' · ') || null;
    internet = {
      id: net.id,
      isp,
      down: link?.measured?.down_mbit ?? null,
      up: link?.measured?.up_mbit ?? null,
      // the provider line often says the plan already ("O2 · 1Gbit"): no second "1 Gbit"
      capacity: isp && speedMbit(isp) != null ? null : p?.capacity?.mbit ?? null,
    };
  }

  // physical ports of its routers and switches
  let ports = null;
  for (const n of list) {
    const plan = portPlan(n, nodes);
    if (!plan || n.type === 'ap') continue;
    ports = { used: (ports?.used || 0) + plan.used, total: (ports?.total || 0) + plan.total };
  }

  let lastCheck = null;
  for (const n of list) {
    const u = status?.[n.id]?.updated;
    if (u && (!lastCheck || u > lastCheck)) lastCheck = u;
  }

  return {
    count: stateCounts(list, status),
    internet,
    subnets: tailnet ? [] : siteSubnets(nodes, siteId),
    ports,
    lastCheck,
    tailnet,
    away: list.some((n) => status?.[n.id]?.reason === 'away_from_site'),
  };
}

/** Does a device match the search text? Name, address, Tailscale address, MAC, subtitle. */
export function matchNode(n, query) {
  const q = String(query ?? '').trim().toLowerCase();
  if (!q) return true;
  const mac = formatMac(n.mac).toLowerCase();
  return [n.name, n.address, n.tailscale, n.meta, n.id, n.mac, mac]
    .some((v) => v && String(v).toLowerCase().includes(q));
}

/** How LuNetka reaches a location, from its own status and the reach of the
 *  location's subnets ({subnet: 'local'|'routed'|'unreachable'|'unknown'}):
 *  'tailnet' | 'away' | 'local' | 'routed' | 'unreachable' | null (nothing to say). */
export function siteReach(summary, reach = {}) {
  if (summary.tailnet) return 'tailnet';
  if (summary.away) return 'away';
  const r = summary.subnets.map((s) => reach[s]).filter(Boolean);
  for (const k of ['local', 'routed', 'unreachable']) if (r.includes(k)) return k;
  return null;
}
