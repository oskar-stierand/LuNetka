// Settings suggestions for the Tailscale layer (see backend/tailnet.py).
// A match is {node, peer: {name, ip, dns, online}, match: explicit|address|name, linked, duplicate}.
// Pure functions — tested with `npm test`.

export const matchKey = (m) => `${m.node}|${m.peer.name}`;

/** Does this match still need the user's decision, given the current draft? */
export function needsAction(m, nodes, ignored = new Set()) {
  if (ignored.has(matchKey(m))) return false;
  const node = nodes.find((n) => n.id === m.node);
  if (!node) return false;
  if (m.duplicate && nodes.some((n) => n.id === m.duplicate)) return true;
  return m.match === 'name' && !node.tailscale;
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
