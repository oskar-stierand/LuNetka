// Port counts of routers / switches / APs (`node.ports` in the config), drawn as
// sockets on the device's card. Pure helpers, tested with `npm test`.
// (`ports.js` is the open-port scan; this is the physical ports.)

/** Device types that can have a port count; only a router has WAN ports (backend/schema.py). */
export const PORT_TYPES = ['router', 'switch', 'ap'];
export const MAX_LAN_PORTS = 52;
export const MAX_WAN_PORTS = 2;

const kindOf = (n) => n?.link?.kind || 'cable';
// links that take a physical port: a cable, or the line from the internet node to a router's WAN
const wired = (kind) => kind === 'cable' || kind === 'internet';

/**
 * Which socket each device connected to `node` sits in. Returns null when the
 * device has no port count (the card is drawn as before). The same rules as
 * `assign_sockets` in backend/layout.py:
 *
 * - Cable children with a pinned socket (`link.socket`) take it.
 * - The device's own uplink (a cable or internet link to its parent) goes into
 *   the first WAN port of a router (drawn on the card's top edge); on a switch or
 *   AP, or a router without a WAN port, it takes the lowest LAN port left, which
 *   is port 1 unless a child is pinned there.
 * - The other cable children fill the free LAN ports in config order; those that
 *   do not fit end up in `over`. A pin the backend would refuse (out of range,
 *   taken) is treated as no pin.
 * - Wi-Fi children go to the antenna (`wifi`); Tailscale children take no port.
 *
 * nodes: {id: node} or [node]
 * → {lan: [{n, id, up, pinned}], wan: [{n, id, up}], total, used, free, over: [id], wifi: [id], up: 'wan'|'lan'|null}
 */
export function portPlan(node, nodes) {
  if (!node?.ports || !PORT_TYPES.includes(node.type)) return null;
  const total = Math.max(0, Math.min(MAX_LAN_PORTS, Number(node.ports.lan) || 0));
  if (!total) return null;
  const wanCount = node.type === 'router' ? Math.max(0, Math.min(MAX_WAN_PORTS, Number(node.ports.wan) || 0)) : 0;
  const lan = Array.from({ length: total }, (_, i) => ({ n: i + 1, id: null, up: false, pinned: false }));
  const wan = Array.from({ length: wanCount }, (_, i) => ({ n: i + 1, id: null, up: false }));

  const list = Array.isArray(nodes) ? nodes : Object.values(nodes || {});
  const kids = list.filter((c) => c && c.parent === node.id && c.id !== node.id);
  const cables = kids.filter((c) => wired(kindOf(c)));
  const placed = new Set();
  for (const c of cables) {
    const s = pinOf(c);
    if (s && s <= total && !lan[s - 1].id) {
      lan[s - 1] = { n: s, id: c.id, up: false, pinned: true };
      placed.add(c.id);
    }
  }

  let up = null;
  if (node.parent && wired(kindOf(node))) {
    if (wan.length) { wan[0] = { n: 1, id: node.parent, up: true }; up = 'wan'; }
    else {
      const free = lan.find((x) => !x.id);
      if (free) { free.id = node.parent; free.up = true; up = 'lan'; }
    }
  }

  const over = [];
  let next = 0;
  for (const c of cables) {
    if (placed.has(c.id)) continue;
    while (next < lan.length && lan[next].id) next++;
    if (next < lan.length) lan[next].id = c.id;
    else over.push(c.id);
  }
  const wifi = kids.filter((c) => kindOf(c) === 'wifi').map((c) => c.id);
  const used = lan.filter((s) => s.id).length;
  return { lan, wan, total, used, free: total - used, over, wifi, up };
}

/** The pinned socket of a cable child (`link.socket`), or null. */
export function pinOf(n) {
  if (kindOf(n) !== 'cable') return null;
  const s = Math.trunc(Number(n?.link?.socket));
  return Number.isFinite(s) && s >= 1 ? s : null;
}

/** The LAN socket `childId` sits in on `plan`'s device, or null. */
export function socketOf(plan, childId) {
  return plan?.lan.find((x) => x.id === childId && !x.up)?.n ?? null;
}

/**
 * Choices for the "Port on <parent>" select in the device form: every LAN port
 * of `parent` that no other cable child is pinned to, so the current pin stays
 * listed. → [{n, by}] where `by` is the device placed there automatically now
 * (an unpinned child or the uplink; it moves when this port is picked), or [] when
 * the parent has no port count.
 */
export function socketChoices(parent, nodes, childId) {
  if (!parent?.ports || !PORT_TYPES.includes(parent.type)) return [];
  const list = (Array.isArray(nodes) ? nodes : Object.values(nodes || {})).filter((c) => c?.id !== childId);
  const plan = portPlan(parent, list);
  if (!plan) return [];
  return plan.lan.filter((x) => !x.pinned).map((x) => ({ n: x.n, by: x.id }));
}

/** Port plans of every device that has a port count: {id: plan}. */
export function portPlans(nodes) {
  const out = {};
  const list = Array.isArray(nodes) ? nodes : Object.values(nodes || {});
  for (const n of list) {
    const p = portPlan(n, list);
    if (p) out[n.id] = p;
  }
  return out;
}

/**
 * Where the line of a tree link a (parent) → b (child) ends on the cards, as
 * socket keys (the `data-sock` attributes on the card): {a: key|null, b: key|null}.
 * null = the card's centre, as before. Keys: 'lan-<n>', 'wan-<n>', 'over', 'wifi'.
 */
export function socketEnds(plans, a, b) {
  const pa = plans[a];
  const pb = plans[b];
  let ka = null;
  if (pa) {
    const s = pa.lan.find((x) => x.id === b && !x.up);
    if (s) ka = `lan-${s.n}`;
    else if (pa.over.includes(b)) ka = 'over';
    else if (pa.wifi.includes(b)) ka = 'wifi';
  }
  let kb = null;
  if (pb && pb.up) {
    const s = (pb.up === 'wan' ? pb.wan : pb.lan).find((x) => x.up && x.id === a);
    if (s) kb = `${pb.up}-${s.n}`;
  }
  return { a: ka, b: kb };
}

/** Rows of LAN sockets on the card: at most `per` sockets a row (the socket size is fixed). */
export function socketRows(count, per = 8) {
  if (count <= 0) return [];
  const rows = Math.ceil(count / per);
  const size = Math.ceil(count / rows);
  return Array.from({ length: rows }, (_, i) => [i * size, Math.min(count, (i + 1) * size)]);
}

/** Form value → config `link.socket`: a port number, or undefined (automatic). */
export function cleanSocket(kind, value) {
  if ((kind || 'cable') !== 'cable') return undefined;
  const s = Math.trunc(Number(value));
  return String(value ?? '').trim() && Number.isFinite(s) && s >= 1 && s <= MAX_LAN_PORTS ? s : undefined;
}

/** Form value → config value: {lan, wan?} or undefined (no port count / wrong type). */
export function cleanPorts(type, lan, wan) {
  if (!PORT_TYPES.includes(type)) return undefined;
  const l = Math.trunc(Number(lan));
  if (!String(lan ?? '').trim() || !Number.isFinite(l) || l < 1) return undefined;
  const out = { lan: Math.min(MAX_LAN_PORTS, l) };
  const w = Math.trunc(Number(wan));
  if (type === 'router' && Number.isFinite(w) && w > 0) out.wan = Math.min(MAX_WAN_PORTS, w);
  return out;
}
