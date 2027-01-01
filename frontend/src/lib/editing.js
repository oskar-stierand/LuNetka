// Helpers for the settings editor (pure functions; tested with `npm test`).

import { cleanPorts, cleanSocket, cleanUplinkSocket } from './sockets.js';
import { cleanMacInput } from './mac.js';
import { canMesh } from './links.js';
import { ALWAYS_ON_TYPES, DYNAMIC_IP_TYPES, LEAVING_TYPES } from './wizard.js';

/** Never checked, so "always on" makes no sense (NO_CHECK_TYPES in backend/review.py). */
export const NO_CHECK_TYPES = new Set(['internet', 'tailscale']);

export const MONITOR_TYPES = ['ping', 'http', 'tailscale', 'home_assistant', 'truenas', 'unifi', 'pangolin'];
// checks that talk to an address: their target, else the device's address (schema.TARGET_MONITORS)
const TARGET_MONITORS = new Set(['ping', 'tailscale', 'unifi']);

/** Default monitor of a given type (what the form starts with). */
/** The backend's default (schema.HomeAssistantMonitor.down_states). */
export const HA_DOWN_STATES = ['unavailable', 'unknown', 'off', 'none'];

/** Is this entity state one the check counts as down? `downStates`: the form's comma list. */
export const isDownState = (state, downStates) =>
  String(downStates || '').split(',').map((s) => s.trim().toLowerCase()).filter(Boolean)
    .includes(String(state ?? 'none').toLowerCase());

export function newMonitor(type) {
  switch (type) {
    case 'ping': return { type, target: '', port: '', timeout: 2 };
    case 'http': return { type, url: 'http://', timeout: 5, max_status: 400, verify_tls: true };
    case 'tailscale': return { type, target: '' };
    case 'home_assistant': return { type, entity: '', down_states: HA_DOWN_STATES.join(', '), verify_tls: true };
    case 'truenas': return { type, verify_tls: true };
    case 'pangolin': return { type };
    case 'unifi': return { type, target: '', timeout: 2 };
    default: return null;
  }
}

/** What a check still needs before it can be saved: a translation key or null. */
export function monitorProblem(m) {
  if (!m) return null;
  if (m.type === 'home_assistant' && !String(m.entity || '').trim()) return 'settings.entity_required';
  if (m.type === 'http' && !/^https?:\/\/[^/\s]+/i.test(String(m.url || '').trim())) return 'settings.url_required';
  return null;
}

const NUMERIC = new Set(['port', 'timeout', 'max_status']);

/** Form values → config values: drop empty strings, convert numbers. */
export function cleanMonitor(m) {
  if (!m || !m.type) return undefined;
  const out = {};
  for (const [k, v] of Object.entries(m)) {
    if (v === '' || v === null || v === undefined) continue;
    if (NUMERIC.has(k)) {
      const n = Number(v);
      if (!Number.isNaN(n)) out[k] = n;
    } else if (k === 'down_states' && typeof v === 'string') {
      out[k] = v.split(',').map((s) => s.trim()).filter(Boolean);
    } else {
      out[k] = v;
    }
  }
  return out;
}

/** Should the device run all the time: what the user set, else by its type
 *  (the same rule as `always_on` in backend/review.py). */
export const isAlwaysOn = (n) => (typeof n.always_on === 'boolean' ? n.always_on : ALWAYS_ON_TYPES.includes(n.type));

/** Is a new address of the device taken over by itself: what the user set, else by its
 *  type (the same rule as `follows` in backend/addresses.py). */
export const isDynamicIp = (n) => (typeof n.dynamic_ip === 'boolean' ? n.dynamic_ip : DYNAMIC_IP_TYPES.includes(n.type));

/** Does the device leave the network (then no answer is not an outage): what the user set,
 *  else by its type, unless it should run all the time (`leaves` in backend/absence.py). */
const leavesByDefault = (n) => LEAVING_TYPES.includes(n.type) && n.always_on !== true;
export const mayLeave = (n) => (typeof n.may_leave === 'boolean' ? n.may_leave : leavesByDefault(n));

/** A node as edited in the form → a clean config node. */
export function cleanNode(n) {
  const out = { id: n.id, type: n.type || 'other', name: String(n.name || '').trim() || n.id };
  if (n.parent) {
    out.parent = n.parent;
    if (n.site) out.site = n.site; // explicit site on a child = shown as root of another tree
    const link = { kind: n.link?.kind || 'cable' };
    if (link.kind === 'cable' && n.link?.medium) link.medium = n.link.medium;
    if (n.link?.mesh && canMesh(out.type, link)) link.mesh = true;
    if (n.link?.label?.trim()) link.label = n.link.label.trim();
    if (String(n.link?.port ?? '').trim()) link.port = String(n.link.port).trim();
    const socket = cleanSocket(link.kind, n.link?.socket);
    if (socket) link.socket = socket;
    out.link = link;
  } else {
    out.site = n.site;
  }
  for (const k of ['address', 'meta', 'tailscale', 'pangolin']) if (n[k]?.trim?.()) out[k] = n[k].trim();
  const mac = cleanMacInput(n.mac);
  if (mac) out.mac = mac; // an invalid one is blocked in the form (macProblem)
  if (n.hub) out.hub = true;
  if (n.dhcp && !NO_CHECK_TYPES.has(out.type)) out.dhcp = true;
  // SNMP / iperf3 need an address to talk to
  if (n.snmp && out.address) out.snmp = true;
  if (n.iperf3 && out.address) out.iperf3 = true;
  // stored only when it differs from the type's default, so a later change of the type applies
  if (typeof n.always_on === 'boolean' && !NO_CHECK_TYPES.has(out.type) && n.always_on !== ALWAYS_ON_TYPES.includes(out.type)) out.always_on = n.always_on;
  if (typeof n.dynamic_ip === 'boolean' && !NO_CHECK_TYPES.has(out.type) && n.dynamic_ip !== DYNAMIC_IP_TYPES.includes(out.type)) out.dynamic_ip = n.dynamic_ip;
  if (typeof n.may_leave === 'boolean' && !NO_CHECK_TYPES.has(out.type) && n.may_leave !== leavesByDefault(out)) out.may_leave = n.may_leave;
  // port count: router / switch / AP only, WAN only on a router (dropped when the type changes)
  const ports = cleanPorts(out.type, n.ports?.lan, n.ports?.wan, n.ports?.sfp);
  if (ports) out.ports = ports;
  if (out.link) {
    const own = cleanUplinkSocket(out.link.kind, n.link?.uplink_socket, ports);
    if (own) out.link.uplink_socket = own;
  }
  const fields = Object.fromEntries((n.fieldRows || Object.entries(n.fields || {}))
    .map(([k, v]) => [String(k).trim(), String(v ?? '').trim()]).filter(([k]) => k));
  if (Object.keys(fields).length) out.fields = fields;
  const m = cleanMonitor(n.monitor);
  // ping / tailscale / unifi need something to check; without an address the device is only drawn
  const needsTarget = m && TARGET_MONITORS.has(m.type);
  if (m && !(needsTarget && !out.address && !m.target)) out.monitor = m;
  return out;
}

/** Ids of `id` and everything below it (to keep the parent picker free of loops). */
export function descendants(nodes, id) {
  const out = new Set([id]);
  let grew = true;
  while (grew) {
    grew = false;
    for (const n of nodes) if (n.parent && out.has(n.parent) && !out.has(n.id)) { out.add(n.id); grew = true; }
  }
  return out;
}

/** Site a node ends up in (own site or inherited from its parents). */
export function siteOf(nodes, id) {
  const byId = Object.fromEntries(nodes.map((n) => [n.id, n]));
  const seen = new Set();
  let cur = byId[id];
  while (cur && !seen.has(cur.id)) {
    if (cur.site) return cur.site;
    seen.add(cur.id);
    cur = cur.parent ? byId[cur.parent] : null;
  }
  return null;
}

/** Location of a node as shown in the form: its own explicit site, or its parent's. */
export function formSite(nodes, node) {
  return node.site || (node.parent && siteOf(nodes, node.parent)) || '';
}

/**
 * Store the location picked in the form: a child of a device in the same location
 * inherits it (no explicit site); a top-of-tree device, or one connected to a
 * device in another location, keeps an explicit site.
 */
export function applyFormSite(nodes, form) {
  const loc = form.loc || form.site || '';
  const parentSite = form.parent ? siteOf(nodes, form.parent) : null;
  return { ...form, site: form.parent && parentSite === loc ? '' : loc };
}

/** Default parent for a new device in a location: its router, else its first device. */
export function defaultParent(nodes, siteId) {
  const here = nodes.filter((n) => siteOf(nodes, n.id) === siteId);
  return (here.find((n) => n.type === 'router') || here.find((n) => n.type === 'modem5g')
    || here.find((n) => n.hub) || here[0])?.id || '';
}

/**
 * A location with everything in it: its nodes (also those hanging below them
 * through `parent`), the extra links touching them. Returns the counts and a
 * copy of the config without them. A node of another location whose parent
 * goes away keeps its own location and loses only the parent.
 */
export function removeSite(config, siteId) {
  const gone = new Set(config.nodes.filter((n) => siteOf(config.nodes, n.id) === siteId).map((n) => n.id));
  const links = config.links || [];
  const keptLinks = links.filter((l) => !gone.has(l.a) && !gone.has(l.b));
  const nodes = config.nodes.filter((n) => !gone.has(n.id)).map((n) => {
    if (!n.parent || !gone.has(n.parent)) return n;
    const { parent: _p, ...rest } = n;
    return rest;
  });
  return {
    config: { ...config, sites: config.sites.filter((s) => s.id !== siteId), nodes, links: keptLinks },
    nodes: gone.size,
    links: links.length - keptLinks.length,
  };
}
