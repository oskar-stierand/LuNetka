// Turning found devices (LAN scan / Tailscale list) into wizard rows or config
// nodes. Pure functions — tested with `npm test`.
import { uniqueId } from './ids.js';

const norm = (a) => String(a ?? '').trim().toLowerCase();

/** Set of addresses already in use (to mark found devices that are on the map). */
export function knownAddresses(items) {
  const out = new Set();
  for (const x of items) {
    if (norm(x?.address)) out.add(norm(x.address));
    if (norm(x?.monitor?.target)) out.add(norm(x.monitor.target));
    if (norm(x?.tailscale)) out.add(norm(x.tailscale));
  }
  return out;
}

export const isKnown = (known, ...addresses) => addresses.some((a) => norm(a) && known.has(norm(a)));

/** Phones and laptops are usually on Wi-Fi, everything else on a cable. */
export const linkFor = (type) => (type === 'phone' || type === 'laptop' ? 'wifi' : 'cable');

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

/** LAN results → config nodes connected to `parent`, checked by ping. */
export function lanNodes(found, parent, takenIds) {
  const taken = new Set(takenIds);
  return found.map((f) => {
    const node = {
      id: uniqueId(f.name || f.ip, taken, 'device'), type: f.type || 'other', name: f.name || f.ip,
      parent, link: { kind: linkForFound(f) }, address: f.ip,
    };
    // a random Wi-Fi address changes, so only a real hardware address is kept
    if (f.mac && !f.private_mac) node.mac = f.mac;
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
  const router = pickRouter(found, gateway || site.router.address);
  if (router) {
    if (!site.router.address.trim()) site.router.address = router.ip;
    if (!site.router.name.trim()) site.router.name = router.name;
    if (router.hostname && site.router.address.trim() === router.ip) site.router.hostname = router.hostname;
  }
  const have = new Set([site.router.address, site.switch.address, site.ap.address, ...site.devices.map((d) => d.address)]
    .map(norm).filter(Boolean));
  for (const f of found) {
    if (f === router || have.has(norm(f.ip))) continue;
    const slot = f.type === 'switch' ? site.switch : f.type === 'ap' ? site.ap : null;
    if (slot && !slot.enabled) {
      Object.assign(slot, { enabled: true, name: f.name || f.ip, address: f.ip, ...(f.hostname ? { hostname: f.hostname } : {}),
        ...(f.unifi ? { unifi: true } : {}) });
      continue;
    }
    const check = checkFor(f);
    site.devices.push({ ...newDevice('router'), name: f.name || f.ip, type: f.type || 'other', address: f.ip,
      link: linkForFound(f), ...(f.hostname ? { hostname: f.hostname } : {}), ...(check ? (check.port ? { port: check.port } : {}) : { noCheck: true }),
      ...(check?.type === 'unifi' ? { unifi: true } : {}) });
  }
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
