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

/** LAN results → config nodes connected to `parent`, checked by ping. */
export function lanNodes(found, parent, takenIds) {
  const taken = new Set(takenIds);
  return found.map((f) => {
    const node = {
      id: uniqueId(f.name || f.ip, taken, 'device'), type: f.type || 'other', name: f.name || f.ip,
      parent, link: { kind: linkFor(f.type) }, address: f.ip, monitor: { type: 'ping' },
    };
    const meta = [f.manufacturer, f.model].filter(Boolean).join(' ');
    if (meta && meta !== node.name) node.meta = meta;
    return node;
  });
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
