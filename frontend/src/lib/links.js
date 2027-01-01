// What a link looks like on the map and in the pickers. A fiber cable is a link of kind
// "cable" with `medium: "fiber"` (backend/schema.py): it takes a port and counts as a
// cable everywhere, only its look and name differ. Pure helpers, tested with `npm test`.

/** The looks offered in the pickers and the legend; `link.<look>` is the name, LINK_ICONS[look] the icon. */
export const LINK_LOOKS = ['cable', 'fiber', 'wifi', 'internet', 'virtual', 'tailscale'];

/** {kind, medium} of a link or a map line → its look. */
export const linkLook = (l) => {
  const kind = l?.kind || 'cable';
  return kind === 'cable' && l?.medium === 'fiber' ? 'fiber' : kind;
};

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
