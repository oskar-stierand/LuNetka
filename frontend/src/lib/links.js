// What a link looks like on the map and in the pickers. A fiber cable is a link of kind
// "cable" with `medium: "fiber"` (backend/schema.py): it takes a port and counts as a
// cable everywhere, only its look and name differ. Pure helpers, tested with `npm test`.

/** The looks offered in the pickers and the legend; `link.<look>` is the name, LINK_ICONS[look] the icon. */
export const LINK_LOOKS = ['cable', 'fiber', 'wifi', 'internet', 'virtual', 'tailscale'];
/** What the legend explains: also the Wi-Fi backhaul of a mesh, which is a switch of its own in the form. */
export const LEGEND_LOOKS = ['cable', 'fiber', 'wifi', 'mesh', 'internet', 'virtual', 'tailscale'];

/** The legend also explains the Pangolin line, which is only drawn from the live status. */
export const legendLooks = (pangolin) => (pangolin ? [...LEGEND_LOOKS, 'pangolin'] : LEGEND_LOOKS);

/** {kind, medium} of a link → the look picked in a form (a mesh backhaul is picked as Wi-Fi or a cable). */
export const pickedLook = (l) => {
  const kind = l?.kind || 'cable';
  return kind === 'cable' && l?.medium === 'fiber' ? 'fiber' : kind;
};
/** {kind, medium, mesh} of a link or a map line → its look. A mesh backhaul over a cable looks like the cable. */
export const linkLook = (l) => (l?.mesh && l.kind === 'wifi' ? 'mesh' : pickedLook(l));

/** A look picked in a form → what the config stores. */
export const lookFields = (look) => (look === 'fiber' ? { kind: 'cable', medium: 'fiber' } : { kind: look, medium: undefined });

/** A virtual machine and a container run on a device: no cable, no port of its own. */
export const isVirtual = (type) => type === 'vm' || type === 'container';
const HOSTS = new Set(['nas', 'server', 'pi', 'desktop', 'laptop', 'vm', 'other']);

/** The kind of link that fits after the type or the parent changed: a VM or container on a
 *  device that can run it is `virtual` (also one once guessed to be on Wi-Fi); for anything else `virtual` goes back to a cable. */
export function fittingKind(kind, type, parentType) {
  const runs = isVirtual(type) && HOSTS.has(parentType);
  if (runs && ['cable', 'wifi'].includes(kind || 'cable')) return 'virtual';
  return kind === 'virtual' && !runs ? 'cable' : kind || 'cable';
}

// ---- mesh networks: `link.mesh` marks a node of a mesh, the link is its backhaul

// MESH_TYPES / MESH_KINDS in backend/schema.py
const MESH_TYPES = ['router', 'ap'];
const MESH_KINDS = ['cable', 'wifi'];

/** Can this device, connected by this link, be a mesh node? */
export const canMesh = (type, link) => MESH_TYPES.includes(type) && MESH_KINDS.includes(link?.kind || 'cable');

/**
 * Who is what in a mesh: {id: 'node' | 'main'}. The main router is not marked in the config:
 * it is the nearest router or access point above a node that is not a node itself (there can be
 * switches and other nodes on the way).
 */
export function meshRoles(nodes) {
  const byId = new Map(nodes.map((n) => [n.id, n]));
  const isNode = (n) => !!n.link?.mesh && canMesh(n.type, n.link);
  const out = {};
  for (const n of nodes) {
    if (!isNode(n)) continue;
    out[n.id] = 'node';
    const seen = new Set([n.id]);
    let p = byId.get(n.parent);
    while (p && !seen.has(p.id) && (isNode(p) || !MESH_TYPES.includes(p.type))) {
      seen.add(p.id);
      p = byId.get(p.parent);
    }
    if (p && !seen.has(p.id)) out[p.id] = 'main';
  }
  return out;
}
