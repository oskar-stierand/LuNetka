// Turning found devices (LAN scan / Tailscale list) into wizard rows or config
// nodes. Pure functions — tested with `npm test`.
import { uniqueId } from './ids.js';
import { fittingKind } from './links.js';

const norm = (a) => String(a ?? '').trim().toLowerCase();

/** Set of addresses already in use (to mark found devices that are on the map). */
export function knownAddresses(items) {
  const out = new Set();
  for (const x of items) {
    if (norm(x?.address)) out.add(norm(x.address));
    if (norm(x?.monitor?.target)) out.add(norm(x.monitor.target));
    if (norm(x?.tailscale)) out.add(norm(x.tailscale));
    if (norm(x?.mac)) out.add(norm(x.mac));
  }
  return out;
}

export const isKnown = (known, ...addresses) => addresses.some((a) => norm(a) && known.has(norm(a)));

/** Phones, laptops, TVs, streamers and speakers are usually on Wi-Fi, everything else on a cable. */
export const WIFI_TYPES = ['phone', 'laptop', 'tv', 'streamer', 'speaker'];
export const linkFor = (type) => (WIFI_TYPES.includes(type) ? 'wifi' : 'cable');

/** Link of a found device: also Wi-Fi when it uses a random ("private") MAC,
 * which phones and laptops do per Wi-Fi network. */
export const linkForFound = (f) => (f?.private_mac ? 'wifi' : linkFor(f?.type));

const HUB_TYPES = new Set(['router', 'modem5g', 'switch', 'ap', 'hub']);

/** Devices that come and go (phones, laptops, random-MAC devices) or never
 * answer ping: not ticked by default, they would mostly show as down. */
export const isTransient = (f) =>
  f?.type === 'phone' || f?.type === 'laptop' || !!f?.private_mac || f?.answers_ping === false;

/** How to check a found device: the UniFi check if it answered UniFi discovery
 * (no password; adds firmware, uptime and reboots), else ping if it answered
 * ping, else a TCP connect to one of its open services, else nothing (it would
 * always look down). */
export function checkFor(f) {
  if (f?.unifi) return { type: 'unifi' };
  if (f?.answers_ping !== false) return { type: 'ping' };
  const port = (f.ports || [])[0];
  return port ? { type: 'ping', port } : undefined;
}

/** A readable name for a device known only by its address: "Phone .131"
 * (the first part of a label like "Phone / tablet"). */
export const nameForFound = (f, typeLabel) =>
  f.name && f.name !== f.ip ? f.name : `${String(typeLabel).split(' / ')[0]} .${String(f.ip).split('.').pop()}`;

/** Name sources (backend/names.py) that are called the same in every language. */
const NAME_PROTOCOLS = { dns: 'DNS', upnp: 'UPnP', unifi: 'UniFi', tplink: 'TP-Link', snmp: 'SNMP', mdns: 'mDNS',
  netbios: 'NetBIOS', llmnr: 'LLMNR' };

/** "mDNS", "client list" …: where a found name comes from. */
export const nameSourceLabel = (source, t) => NAME_PROTOCOLS[source] || t(`discover.name_src_${source}`);

/** The source of the name a row has now ('' once the user typed another one), and
 * the other names found for it. */
export function nameOrigin(r) {
  const names = r.names || [];
  const now = String(r.name || '').trim();
  return { source: names.find((n) => n.name === now)?.source || '', others: names.filter((n) => n.name !== now) };
}

/** LAN results → config nodes connected to `parent`, checked by ping. */
export function lanNodes(found, parent, takenIds) {
  const taken = new Set(takenIds);
  return found.map((f) => {
    const node = {
      id: uniqueId(f.name || f.ip, taken, 'device'), type: f.type || 'other', name: f.name || f.ip,
      parent, link: { kind: linkForFound(f) }, address: f.ip,
    };
    // also a random one: a phone keeps it for its Wi-Fi network, and it is what the
    // device is recognized by when DHCP gives it another IP address
    if (f.mac) node.mac = f.mac;
    const monitor = checkFor(f);
    if (monitor) node.monitor = monitor;
    if (HUB_TYPES.has(node.type)) node.hub = true;
    const meta = [f.manufacturer, f.model].filter(Boolean).join(' ');
    if (meta && meta !== node.name) node.meta = meta;
    return node;
  });
}

/** The router among scan results: the gateway, else what calls itself a
 * router (UPnP IGD), else the usual .1 address. */
export function pickRouter(found, gateway = '') {
  const gw = norm(gateway);
  return (gw && found.find((f) => norm(f.ip) === gw))
    || found.find((f) => f.type === 'router')
    || found.find((f) => /\.1$/.test(f.ip))
    || null;
}

/** The router node already on the map for a scanned network (its gateway's
 * address is a router on the map), or null: the network is new. */
export function mappedRouter(found, nodes) {
  const r = pickRouter(found);
  if (!r) return null;
  return nodes.find((n) => (n.type === 'router' || n.type === 'modem5g') && norm(n.address) === norm(r.ip)) || null;
}

/**
 * A proposed map of one location from a LAN scan: internet → router → every
 * other device. The router answers for the whole network, so everything else
 * is connected to it; switches and access points become hubs the user can
 * move devices under. Returns the new nodes (ids unique among `takenIds`).
 */
export function scanSiteNodes(found, siteId, takenIds, labels, gateway = '') {
  const taken = new Set(takenIds);
  const router = pickRouter(found, gateway);
  const net = { id: uniqueId(`${siteId}-internet`, taken), type: 'internet', name: labels.internet, site: siteId };
  const r = {
    id: uniqueId(`${siteId}-router`, taken), type: 'router', name: router?.name || labels.router,
    parent: net.id, link: { kind: 'internet' }, hub: true,
    ...(router ? { address: router.ip, monitor: { type: 'ping' } } : {}),
    ...(router?.mac && !router.private_mac ? { mac: router.mac } : {}),
  };
  const rest = found.filter((f) => f !== router);
  if (rest.some((f) => 'parentKey' in f)) { // reviewed rows: each under its confirmed parent
    const ids = router ? { [`ip:${router.ip}`]: r.id } : {};
    return [net, r, ...confirmedNodes(rest.map((f) => ({ ...f, confirmed: true })), taken, r.id, [], ids)];
  }
  return [net, r, ...lanNodes(rest, r.id, taken)];
}

/**
 * The same proposal for a wizard site (see wizard.js newSite): the router's
 * name and address; the first switch and access point found take the site's
 * switch / AP place (so devices can be moved under them); one device row per
 * other device, connected to the router. Changes `site` in place; devices
 * already in it are kept.
 */
export function applyScanToSite(site, found, gateway = '', newDevice) {
  let router = pickRouter(found, gateway || site.router.address);
  // the site has its router already: another one (a mesh node, the provider's box) is a device
  if (router && site.router.address.trim() && norm(site.router.address) !== norm(router.ip)) router = null;
  if (router) {
    if (!site.router.address.trim()) site.router.address = router.ip;
    if (!site.router.name.trim()) site.router.name = router.name;
    if (router.hostname && site.router.address.trim() === router.ip) site.router.hostname = router.hostname;
  }
  const have = new Set([site.router.address, site.switch.address, site.ap.address, ...site.devices.map((d) => d.address)]
    .map(norm).filter(Boolean));
  const rest = [];
  // the first switch and AP take the site's slots first, so devices found behind
  // them (their suggested parent) can be connected there
  for (const f of found) {
    if (f === router || have.has(norm(f.ip))) continue;
    const slot = f.type === 'switch' ? site.switch : f.type === 'ap' ? site.ap : null;
    if (slot && !slot.enabled) {
      Object.assign(slot, { enabled: true, name: f.name || f.ip, address: f.ip, ...(f.hostname ? { hostname: f.hostname } : {}),
        ...(f.unifi ? { unifi: true } : {}) });
      continue;
    }
    rest.push(f);
  }
  for (const f of rest) {
    const check = checkFor(f);
    const s = activeSuggestion(f);
    site.devices.push({ ...newDevice(wizardVia(f, site)), name: f.name || f.ip, type: f.type || 'other', address: f.ip,
      link: s?.link === 'wifi' || s?.link === 'cable' ? s.link : linkForFound(f),
      ...(f.hostname ? { hostname: f.hostname } : {}), ...(check ? (check.port ? { port: check.port } : {}) : { noCheck: true }),
      ...(check?.type === 'unifi' ? { unifi: true } : {}) });
  }
  return site;
}

/**
 * The wizard's found list is the choice itself: the ticked devices are on the
 * proposed map, with no button to press. Called on every change of the list:
 * what the list put there and is no longer ticked leaves, the rest follows the
 * list's names and types, new ticks are added. What the user wrote by hand stays.
 */
export function syncScanToSite(site, found, newDevice) {
  const want = new Map(found.map((f) => [norm(f.ip), f]));
  const gone = (x) => x.fromScan && !want.has(norm(x.address));
  if (site.devices.some(gone)) site.devices = site.devices.filter((d) => !gone(d));
  for (const slot of [site.switch, site.ap]) {
    if (slot.enabled && gone(slot)) {
      Object.assign(slot, { enabled: false, name: '', address: '', fromScan: false });
      delete slot.hostname; delete slot.unifi; delete slot.mesh; delete slot.link;
    }
  }
  if (gone(site.router)) {
    Object.assign(site.router, { name: '', address: '', fromScan: false });
    delete site.router.hostname;
  }
  const parts = () => [site.router, site.switch, site.ap, ...site.devices];
  for (const x of parts()) {
    const f = x.fromScan && want.get(norm(x.address));
    if (!f) continue;
    if (x.name !== (f.name || f.ip)) x.name = f.name || f.ip;
    if (site.devices.includes(x) && f.type && x.type !== f.type) x.type = f.type;
  }
  const before = new Set(parts().map((x) => norm(x.address)).filter(Boolean));
  applyScanToSite(site, found, site.router.address, newDevice);
  for (const x of parts()) {
    const a = norm(x.address);
    if (a && want.has(a) && !before.has(a)) x.fromScan = true;
  }
  site.scanPicked = found.map((f) => f.ip);
  return site;
}

/**
 * Tailscale devices → config additions. Uses the first node of type `tailscale`
 * as the parent; if there is none, a "Tailscale" location and node are created.
 * Returns {sites: [...new sites], nodes: [...new nodes]}.
 */
export function tailscaleAdditions(devices, config, labels) {
  const takenIds = new Set(config.nodes.map((n) => n.id));
  const sites = [];
  const nodes = [];
  let tailnet = config.nodes.find((n) => n.type === 'tailscale')?.id;
  if (!tailnet) {
    const site = uniqueId('tailscale', new Set(config.sites.map((s) => s.id)));
    sites.push({ id: site, name: labels.tailscale, position: 'bottom' });
    tailnet = uniqueId('tailnet', takenIds);
    nodes.push({ id: tailnet, type: 'tailscale', name: labels.tailscale, site });
  }
  for (const d of devices) {
    nodes.push({
      id: uniqueId(d.name, takenIds, 'device'), type: d.type || 'other', name: d.name, parent: tailnet,
      link: { kind: 'tailscale', label: d.ip }, address: d.ip, monitor: { type: 'tailscale' },
    });
  }
  return { sites, nodes };
}

// ---------------------------------------------------------------- review by suggested parent
// The search results carry a `suggestion` from the backend (backend/parents.py):
// {parent: {node: id} | {ip}, confidence: strong|medium|weak|guess, reason, params,
// link, port, socket}. The review groups the found devices under their parent; the
// user confirms or corrects each one, and only confirmed devices are added (as
// unsaved changes, saved from Settings).

/** 'node:<id>' | 'ip:<ip>' | '' — a parent as a select value and group key. */
/** The node on the map that a found device is: what the backend recognized (`node`: by the
 * MAC and the current address), else by address, name or MAC. Not the node whose address
 * this is in the config when that device itself was found elsewhere (`not_node`, or its MAC
 * at another address of the same search, `results`). */
export function mapNode(r, nodes, results = []) {
  const told = r.node && nodes.find((n) => n.id === r.node);
  if (told) return told;
  const elsewhere = (n) => (r.not_node || []).includes(n.id) || (norm(n.mac) && norm(r.mac) && norm(n.mac) !== norm(r.mac)
    && results.some((x) => norm(x.mac) === norm(n.mac) && x.ip !== r.ip));
  for (const a of [r.ip, r.hostname, r.mac]) {
    const hit = norm(a) && nodes.find((n) => isKnown(knownAddresses([n]), a) && !elsewhere(n));
    if (hit) return hit;
  }
  return null;
}

/** Is a found device on the map already? Without nodes (the wizard) only `known` tells. */
export const onTheMap = (r, { known, nodes = [], results = [] }) =>
  (nodes.length ? !!mapNode(r, nodes, results) : isKnown(known, r.ip, r.hostname, r.mac));

/** Devices on the map found at another address than the config has (not the followed ones):
 * [{id, name, from, to}]. */
export function movedDevices(results, nodes) {
  return results.filter((r) => r.node_moved).map((r) => ({ n: nodes.find((x) => x.id === r.node), to: r.ip }))
    .filter(({ n, to }) => n?.address && n.address !== to).map(({ n, to }) => ({ id: n.id, name: n.name, from: n.address, to }));
}

/** What a found device calls itself: {name, source}, or null when only its model or
 * maker is known. */
export const networkName = (r) => (r.names || []).find((n) => n.source !== 'model' && n.source !== 'vendor') || null;

export const parentKey = (ref) => (ref?.node ? `node:${ref.node}` : ref?.ip ? `ip:${ref.ip}` : '');

export const CONFIDENCE = ['strong', 'medium', 'weak', 'guess'];

/** Review rows from search results. `fallback`: the parent key for a device with
 * no suggestion (the "Connect to" choice, or the found router). Nothing starts
 * confirmed, unless `preconfirm` (the wizard): then everything but the devices that
 * come and go (phones, laptops, the ones that do not answer ping). */
export function reviewRows(results, { known = new Set(), nodes = [], fallback = '', nameFor = (r) => r.name, preconfirm = false } = {}) {
  return results.map((r) => {
    const k = onTheMap(r, { known, nodes, results });
    const suggested = parentKey(r.suggestion?.parent);
    const own = fallback === `ip:${r.ip}`; // the found router itself: it has no parent here
    return { ...r, name: nameFor(r), known: k, confirmed: preconfirm && !k && !isTransient(r),
      parentKey: suggested || (own ? '' : fallback) || '', fallbackParent: !suggested && !own };
  });
}

/** The "connect to" choice changed: rows that were only there for want of a better
 * place move along; a parent the user or the search picked stays. Changes rows in place. */
export function moveFallback(rows, from, to) {
  for (const r of rows) if (r.fallbackParent && !r.known && r.parentKey === from) r.parentKey = to;
  return rows;
}

const HUBS = new Set(['router', 'modem5g', 'switch', 'ap', 'hub']);

/** Where a row can be connected: hubs on the map, plus found routers / switches /
 * APs from the same search (not the row itself), plus whatever is chosen now. */
export function parentChoices(row, rows, nodes) {
  const out = nodes.filter((n) => HUBS.has(n.type) || n.hub).map((n) => ({ key: `node:${n.id}`, name: n.name, found: false }));
  for (const r of rows) {
    if (r !== row && r.ip !== row.ip && HUBS.has(r.type) && !r.known) out.push({ key: `ip:${r.ip}`, name: r.name || r.ip, found: true });
  }
  if (row.parentKey && !out.some((c) => c.key === row.parentKey)) {
    out.push({ key: row.parentKey, name: parentName(row.parentKey, rows, nodes), found: row.parentKey.startsWith('ip:') });
  }
  return out;
}

/** A readable name for a parent key. */
export function parentName(key, rows, nodes) {
  if (key.startsWith('node:')) {
    const id = key.slice(5);
    return nodes.find((n) => n.id === id)?.name || id;
  }
  if (key.startsWith('ip:')) {
    const ip = key.slice(3);
    return rows.find((r) => r.ip === ip)?.name || ip;
  }
  return '';
}

/**
 * Rows grouped by their current parent: [{key, name, found, rows}]. Parents on the
 * map come first (in map order), then found parents (by address), then rows
 * without a parent (key ''). Inside a group: devices with evidence first, then by
 * address.
 */
export function groupByParent(rows, nodes, all = rows) {
  const groups = new Map();
  for (const r of rows) {
    const key = r.parentKey || '';
    if (!groups.has(key)) groups.set(key, { key, name: parentName(key, all, nodes), found: key.startsWith('ip:'), rows: [] });
    groups.get(key).rows.push(r);
  }
  const order = new Map(nodes.map((n, i) => [`node:${n.id}`, i]));
  const ipNum = (ip) => String(ip).split('.').reduce((a, b) => a * 256 + (Number(b) || 0), 0);
  const rank = (r) => {
    if (r.known) return 9;
    const s = activeSuggestion(r);
    return s ? CONFIDENCE.indexOf(s.confidence) : 5;
  };
  const out = [...groups.values()];
  for (const g of out) g.rows.sort((a, b) => rank(a) - rank(b) || ipNum(a.ip) - ipNum(b.ip));
  const gkey = (g) => (g.key.startsWith('node:') ? [0, order.get(g.key) ?? 1e6] : g.key ? [1, ipNum(g.key.slice(3))] : [2, 0]);
  return out.sort((a, b) => {
    const [x, y] = [gkey(a), gkey(b)];
    return x[0] - y[0] || x[1] - y[1];
  });
}

/** The suggestion that still applies to a row: the backend's, or the alternative
 * for the parent the user picked, else null (a parent picked by hand). */
export function activeSuggestion(row) {
  const all = [row.suggestion, ...(row.alternatives || [])].filter(Boolean);
  return all.find((s) => parentKey(s.parent) === row.parentKey) || null;
}

/**
 * Confirmed rows → config nodes. A parent that is a device from the same search
 * becomes that device's new node, if it is confirmed too; otherwise the row goes
 * where that device would have gone (its own parent, and so on), and finally to
 * `fallback` (a node id). `ids` pre-maps parent keys to node ids (the new router of
 * a site built from a search). The suggested port name and socket are kept only
 * when the row stays under the suggested parent and the link is a cable.
 */
export function confirmedNodes(rows, takenIds, fallback, nodes = [], ids = {}) {
  const taken = new Set(takenIds);
  const picked = rows.filter((r) => r.confirmed && !r.known);
  const idFor = { ...ids };
  const byIp = new Map(rows.map((r) => [r.ip, r]));
  for (const r of picked) idFor[`ip:${r.ip}`] ??= uniqueId(r.name || r.ip, taken, 'device');
  const resolve = (key, seen = new Set()) => {
    if (idFor[key]) return idFor[key];
    if (key.startsWith('node:') && nodes.some((n) => n.id === key.slice(5))) return key.slice(5);
    if (key.startsWith('ip:') && !seen.has(key)) {
      seen.add(key);
      // added in an earlier batch of the same search: it is a node on the map now
      const onMap = nodes.find((n) => norm(n.address) === norm(key.slice(3)));
      if (onMap) return onMap.id;
      const r = byIp.get(key.slice(3));
      if (r) return resolve(r.parentKey || '', seen);
    }
    return fallback;
  };
  const usedSockets = new Set(nodes.filter((n) => n.link?.socket).map((n) => `${n.parent}#${n.link.socket}`));
  const typeOf = new Map([...nodes.map((n) => [n.id, n.type]), ...picked.map((r) => [idFor[`ip:${r.ip}`], r.type])]);
  return picked.map((r) => {
    const s = activeSuggestion(r);
    const parent = resolve(r.parentKey || '');
    const node = lanNodes([{ ...r, name: (r.name || '').trim() || r.ip }], parent, [])[0];
    node.id = idFor[`ip:${r.ip}`];
    const kind = fittingKind(s?.link || linkForFound(r), node.type, typeOf.get(parent)); // a VM under its host
    node.link = { kind };
    if (kind === 'cable' && s && parentKey(s.parent) === r.parentKey) {
      if (s.port) node.link.port = s.port;
      const key = `${parent}#${s.socket}`;
      if (s.socket && r.parentKey.startsWith('node:') && !usedSockets.has(key)) {
        node.link.socket = s.socket;
        usedSockets.add(key);
      }
    }
    return node;
  });
}

/** In the wizard: which of the site's slots a confirmed device hangs off
 * ('switch' | 'ap' | 'router'), from the addresses those slots got. */
export function wizardVia(row, site) {
  const ip = row.parentKey?.startsWith('ip:') ? row.parentKey.slice(3) : '';
  if (ip && site.switch.enabled && norm(site.switch.address) === norm(ip)) return 'switch';
  if (ip && site.ap.enabled && norm(site.ap.address) === norm(ip)) return 'ap';
  return 'router';
}

// ---------------------------------------------------------------- open services in plain words
// The search probes a fixed list of ports (PROBE_PORTS in backend/discovery.py). A
// newcomer reads "shares files", an admin wants the number: both are always shown,
// "shares files (445) · web interface (80, 443)".
const SERVICE_OF = { 22: 'ssh', 80: 'web', 443: 'web', 445: 'files', 548: 'files', 2049: 'files', 554: 'camera',
  631: 'print', 9100: 'print', 1883: 'mqtt', 3389: 'rdp', 5001: 'dsm', 8006: 'proxmox', 7000: 'airplay',
  8001: 'samsung', 8123: 'ha', 32400: 'plex', 62078: 'apple' };

/** [{service, ports: [..]}] in the order of the first port of each service; a port the
 * list does not know is its own entry with service ''. Port 5000 is AirPlay on Apple
 * devices (with 7000 or 62078) and the web interface of a Synology NAS otherwise. */
export function portServices(ports) {
  const list = [...new Set((ports || []).map(Number).filter((p) => Number.isInteger(p) && p > 0))];
  const apple = list.includes(7000) || list.includes(62078);
  const out = [];
  for (const p of list) {
    const service = p === 5000 ? (apple ? 'airplay' : 'dsm') : SERVICE_OF[p] || '';
    const hit = service && out.find((x) => x.service === service);
    if (hit) hit.ports.push(p);
    else out.push({ service, ports: [p] });
  }
  return out;
}

/** "shares files (445) · web interface (80, 443)": the text for a found device's row. */
export const portsText = (ports, t) => portServices(ports)
  .map((x) => (x.service ? `${t(`discover.service.${x.service}`)} (${x.ports.join(', ')})` : String(x.ports[0]))).join(' · ');

/**
 * Devices confirmed in the search of a location that was empty when the search began.
 * The first batch becomes the location's tree (internet → router → devices); a later
 * batch joins what the first one made (`siteParent`: where devices of that location
 * hang now) instead of a second internet and router. `mapped`: the searched network's
 * router already on the map, in another location.
 */
export function siteBatch(items, siteId, nodes, labels, { mapped = null, siteParent = '' } = {}) {
  const ids = nodes.map((n) => n.id);
  if (mapped) return confirmedNodes(items, ids, mapped.id, nodes);
  if (siteParent) return confirmedNodes(items, ids, siteParent, nodes);
  return scanSiteNodes(items, siteId, ids, labels);
}

// ---- the found devices as a table (the administrator's view of FoundReview)

export const TABLE_COLUMNS = ['name', 'type', 'ip', 'mac', 'maker', 'parent', 'confidence'];

const ipNumber = (ip) => String(ip ?? '').split('.').reduce((a, b) => a * 256 + (Number(b) || 0), 0);
export const makerText = (r) => [r.manufacturer, r.model].filter(Boolean).join(' ');

/** What a row is sorted by in a column: a number for the address and the confidence
 * (strong first; a parent picked by hand after the guesses), text for the rest
 * ('' = nothing to show, always sorted last). `typeLabel(type)` is the translated type. */
export function sortValue(row, column, { rows = [], nodes = [], typeLabel = (x) => x } = {}) {
  if (column === 'ip') return ipNumber(row.ip);
  if (column === 'confidence') {
    const s = activeSuggestion(row);
    return s ? CONFIDENCE.indexOf(s.confidence) : row.parentKey ? CONFIDENCE.length : CONFIDENCE.length + 1;
  }
  if (column === 'type') return typeLabel(row.type) || '';
  if (column === 'maker') return makerText(row);
  if (column === 'parent') return row.parentKey ? parentName(row.parentKey, rows, nodes) : '';
  return String(row[column] ?? '');
}

/** A sorted copy of the rows; `dir` 1 ascending, -1 descending. Rows with nothing in the
 * column stay at the end either way; equal rows keep their order by address. */
export function sortRows(rows, column, dir = 1, ctx = {}) {
  const context = { rows, ...ctx };
  const keyed = rows.map((r) => ({ r, v: sortValue(r, column, context) }));
  const cmp = (a, b) => (typeof a === 'number' && typeof b === 'number' ? a - b
    : String(a).localeCompare(String(b), ctx.locale, { numeric: true, sensitivity: 'base' }));
  keyed.sort((a, b) => {
    const [ea, eb] = [a.v === '', b.v === ''];
    if (ea !== eb) return ea ? 1 : -1;
    return dir * cmp(a.v, b.v) || ipNumber(a.r.ip) - ipNumber(b.r.ip);
  });
  return keyed.map((x) => x.r);
}

/** The next sort after a click on a column header: the same column turns around. */
export const nextSort = (sort, column) => (sort.column === column ? { column, dir: -sort.dir } : { column, dir: 1 });

/** Shift + click in a list of checkboxes: the addresses from the row clicked before to
 * this one, in the order shown ([] when there is no earlier row in the list). */
export function rangeBetween(order, from, to) {
  const [a, b] = [order.indexOf(from), order.indexOf(to)];
  return a < 0 || b < 0 ? [] : order.slice(Math.min(a, b), Math.max(a, b) + 1);
}

/** Set the type or the parent of several rows at once (changes them in place). A row is
 * never made its own parent; a parent set here is the user's choice, so a later change
 * of "connect to" leaves it alone. Returns how many rows changed. */
export function bulkSet(rows, { type = '', parentKey: key = '' } = {}) {
  let n = 0;
  for (const r of rows) {
    let hit = false;
    if (type && r.type !== type) { r.type = type; hit = true; }
    if (key && key !== `ip:${r.ip}` && r.parentKey !== key) { r.parentKey = key; r.fallbackParent = false; hit = true; }
    if (hit) n += 1;
  }
  return n;
}
