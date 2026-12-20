// The device list (#/devices): every device under its location with its history
// chart. Pure helpers, tested with `npm test`.
import { RANGES } from './history.js';
import { siteOf } from './editing.js';
import { matchNode, siteTree } from './sites.js';

export const RANGE_KEY = 'lunetka.devicesRange';

/** The range the list was last shown with (this browser), '24h' by default. */
export function readRange(storage) {
  try {
    const v = storage?.getItem(RANGE_KEY);
    return RANGES.includes(v) ? v : '24h';
  } catch {
    return '24h';
  }
}

export function writeRange(storage, range) {
  try {
    if (RANGES.includes(range)) storage?.setItem(RANGE_KEY, range);
  } catch {
    /* private mode: remembered until a reload */
  }
}

/**
 * The list, one group per location in config order, then a group for devices
 * without a location (id null). In a group the devices follow the map's tree
 * (siteTree). `rows`: monitored devices (they have a history); `quiet`: network
 * elements without a check (no history to draw). Only what matches `query`
 * (lib/sites.js matchNode); empty groups are left out.
 * → [{id, name, rows: [node], quiet: [node]}]
 */
export function deviceGroups(nodes = [], sites = [], query = '') {
  const known = new Set(sites.map((s) => s.id));
  const out = [];
  const add = (group, list) => {
    list = list.filter((n) => matchNode(n, query));
    const rows = list.filter((n) => n.monitor);
    const quiet = list.filter((n) => !n.monitor);
    if (rows.length || quiet.length) out.push({ ...group, rows, quiet });
  };
  for (const s of sites) add({ id: s.id, name: s.name || s.id }, siteTree(nodes, s.id).map((x) => x.node));
  // no location, or one that is not in `sites`: "other", in config order
  add({ id: null, name: null }, nodes.filter((n) => !known.has(siteOf(nodes, n.id))));
  return out;
}

/** The map with a device's detail open: a link and a deep link. */
export const nodeLink = (id) => `#/?node=${encodeURIComponent(id)}`;

/** The device a map hash asks for ('#/?node=<id>'), or null. */
export function linkedNode(hash) {
  const m = String(hash ?? '').match(/^#\/\?(.*)$/);
  if (!m) return null;
  try {
    return new URLSearchParams(m[1]).get('node') || null;
  } catch {
    return null;
  }
}

/**
 * At most `limit` tasks at a time: run(fn) calls fn() when a slot is free and
 * resolves or rejects with its result. Rows that scroll into view queue their
 * history request here, so a long list does not fire a hundred requests at once.
 */
export function queue(limit = 4) {
  let active = 0;
  const waiting = [];
  const next = () => {
    if (active >= limit || !waiting.length) return;
    const { fn, resolve, reject } = waiting.shift();
    active++;
    Promise.resolve()
      .then(fn)
      .then(resolve, reject)
      .finally(() => {
        active--;
        next();
      });
  };
  return {
    run(fn) {
      return new Promise((resolve, reject) => {
        waiting.push({ fn, resolve, reject });
        next();
      });
    },
    get active() {
      return active;
    },
    get waiting() {
      return waiting.length;
    },
  };
}
