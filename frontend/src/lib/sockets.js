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
 * device has no port count (the card is drawn as before).
 *
 * - The device's own uplink (a cable or internet link to its parent) goes into
 *   the first WAN port of a router (drawn on the card's top edge); on a switch or
 *   AP, or a router without a WAN port, it takes LAN port 1 (drawn in the bottom
 *   row with the other LAN ports: there is no separate uplink port).
 * - Cable children fill the free LAN ports in config order (the order they are
 *   drawn in); those that do not fit end up in `over`.
 * - Wi-Fi children go to the antenna (`wifi`); Tailscale children take no port.
 *
 * nodes: {id: node} or [node]
 * → {lan: [{n, id, up}], wan: [{n, id, up}], total, used, free, over: [id], wifi: [id], up: 'wan'|'lan'|null}
 */
export function portPlan(node, nodes) {
  if (!node?.ports || !PORT_TYPES.includes(node.type)) return null;
  const total = Math.max(0, Math.min(MAX_LAN_PORTS, Number(node.ports.lan) || 0));
  if (!total) return null;
  const wanCount = node.type === 'router' ? Math.max(0, Math.min(MAX_WAN_PORTS, Number(node.ports.wan) || 0)) : 0;
  const lan = Array.from({ length: total }, (_, i) => ({ n: i + 1, id: null, up: false }));
  const wan = Array.from({ length: wanCount }, (_, i) => ({ n: i + 1, id: null, up: false }));

  let up = null;
  let next = 0;
  if (node.parent && wired(kindOf(node))) {
    if (wan.length) { wan[0] = { n: 1, id: node.parent, up: true }; up = 'wan'; }
    else { lan[0] = { n: 1, id: node.parent, up: true }; up = 'lan'; next = 1; }
  }

  const over = [];
  const wifi = [];
  const list = Array.isArray(nodes) ? nodes : Object.values(nodes || {});
  for (const c of list) {
    if (!c || c.parent !== node.id || c.id === node.id) continue;
    const kind = kindOf(c);
    if (kind === 'wifi') wifi.push(c.id);
    else if (wired(kind)) {
      if (next < lan.length) lan[next++].id = c.id;
      else over.push(c.id);
    }
  }
  const used = lan.filter((s) => s.id).length;
  return { lan, wan, total, used, free: total - used, over, wifi, up };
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
