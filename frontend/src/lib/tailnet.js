// Settings suggestions for the Tailscale layer (see backend/tailnet.py).
// A match is {node, peer: {name, ip, dns, online}, match: explicit|address|lan|hostname|name, linked, duplicate}.
// Pure functions — tested with `npm test`.

export const matchKey = (m) => `${m.node}|${m.peer.name}`;

/** i18n key of "why we think it is that tailnet device" ({peer}, {ip}). */
export const matchText = (how) =>
  ({ lan: 'tsmatch.same_lan', hostname: 'tsmatch.same_hostname', explicit: 'tsmatch.same_linked', address: 'tsmatch.same_linked' })[how]
  || 'tsmatch.same_name';

/** Does this match still need the user's decision, given the current draft? */
export function needsAction(m, nodes, ignored = new Set()) {
  if (ignored.has(matchKey(m))) return false;
  const node = nodes.find((n) => n.id === m.node);
  if (!node) return false;
  if (m.duplicate && nodes.some((n) => n.id === m.duplicate)) return true;
  return !m.linked && !node.tailscale;
}

/**
 * Link the physical device to its tailnet device (sets `tailscale`) and, with a
 * duplicate card in the Tailscale group, remove that card and its extra links.
 * A duplicate that has devices below it is kept. Returns {nodes, links}.
 */
export function applyMatch(config, m) {
  const ip = m.peer.ip || m.peer.dns || m.peer.name;
  let nodes = config.nodes.map((n) => (n.id === m.node && !n.tailscale ? { ...n, tailscale: ip } : n));
  let links = config.links || [];
  const dup = m.duplicate;
  if (dup && !nodes.some((n) => n.parent === dup)) {
    nodes = nodes.filter((n) => n.id !== dup);
    links = links.filter((l) => l.a !== dup && l.b !== dup);
  }
  return { nodes, links };
}

// ---------------------------------------------------------------- first-run wizard
// The wizard pairs the devices its LAN scan found with tailnet devices before
// anything is saved (POST /api/admin/tailscale/pair → [{key, match, peer}]).

/** Matches the wizard ticks by default: everything surer than a look-alike name. */
export const SURE_MATCH = new Set(['explicit', 'address', 'lan', 'hostname']);

const SLOTS = ['router', 'switch', 'ap'];
const slotKey = (site, slot) => `${site.key}:${slot}`;

/** Every addressed device of the wizard's sites (router, switch, AP, devices):
 * [{key, item, site}] — `item` is the wizard row itself. */
export function wizardItems(sites) {
  const out = [];
  for (const site of sites) {
    for (const slot of SLOTS) {
      const item = site[slot];
      if ((slot === 'router' || item.enabled) && String(item.address ?? '').trim()) {
        out.push({ key: slotKey(site, slot), item, site });
      }
    }
    for (const d of site.devices) if (String(d.address ?? '').trim() && String(d.name ?? '').trim()) out.push({ key: d.key, item: d, site });
  }
  return out;
}

/** What the pairing endpoint needs to know about each wizard device. */
export const pairCandidates = (sites) =>
  wizardItems(sites).map(({ key, item }) => ({
    key, name: item.name, address: String(item.address).trim(), hostname: item.hostname || null, tailscale: item.tailscale || null,
  }));

/** The address the device has in the tailnet (what `node.tailscale` holds). */
export const peerAddress = (peer) => peer.ip || peer.dns || peer.name;

/**
 * Connect the picked pairs: the wizard row gets `tailscale` (the Tailscale layer
 * then shows its VPN state), and a separate tailnet-only row for the same device
 * is dropped so the map shows it once. Changes `sites` and `tailscale` in place.
 */
export function applyPairs(sites, tailscale, pairs) {
  const items = new Map(wizardItems(sites).map((x) => [x.key, x.item]));
  const used = new Set();
  for (const p of pairs) {
    const item = items.get(p.key);
    if (!item) continue;
    item.tailscale = peerAddress(p.peer);
    for (const a of [p.peer.ip, p.peer.dns, p.peer.name]) if (a) used.add(String(a).toLowerCase());
  }
  tailscale.devices = tailscale.devices.filter((d) => !used.has(String(d.address ?? '').trim().toLowerCase()));
}

/** Undo a pairing. */
export function unpair(sites, key) {
  const x = wizardItems(sites).find((w) => w.key === key);
  if (x) delete x.item.tailscale;
}
