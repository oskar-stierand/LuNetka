// The network change log behind the bell (backend/netlog.py): read / unread per
// browser, merging live updates, filters, day groups, folding a flapping device
// and the text of one entry. Pure functions, tested with `npm test`.
//
// Entries come from /api/admin/changes newest first:
//   {id, ts, kind, node, site, source, params}
// "Read" is per browser: localStorage keeps the highest id this browser has seen.
// A browser that has never opened the log starts with nothing unread (the whole
// history is not news); the in-app demo keeps its own mark.

export const SEEN_KEY = 'lunetka.log.seen';
export const MAX_KEEP = 2000; // entries kept in memory (older ones: "Show older" pages again)

export const GROUPS = {
  state: ['down', 'up', 'reboot', 'integration_down', 'integration_up', 'unwatched', 'address_followed', 'address_found', 'absent_long'],
  config: ['config_created', 'site_added', 'site_removed', 'site_renamed', 'node_added', 'node_removed',
    'node_renamed', 'node_moved', 'node_type_changed', 'link_changed', 'socket_changed', 'monitor_changed', 'address_updated'],
  ports: ['ports_opened', 'ports_closed'],
  summary: ['weekly_summary'],
  clients: ['client_new', 'clients_new_many'],
};
const GROUP_OF = Object.fromEntries(Object.entries(GROUPS).flatMap(([g, kinds]) => kinds.map((k) => [k, g])));
export const groupOf = (kind) => GROUP_OF[kind] || 'config';

const ICON = { down: '●', up: '●', reboot: '↻', integration_down: '●', integration_up: '●', unwatched: '○', ports_opened: '⊕', ports_closed: '⊖', node_added: '+',
  node_removed: '−', site_added: '+', site_removed: '−', weekly_summary: '▤', client_new: '◎',
  clients_new_many: '◎', address_followed: '⇄', address_found: '!', address_updated: '⇄', absent_long: '◌' };
export const iconOf = (kind) => ICON[kind] || '✎';

// ---------------------------------------------------------------- read / unread
const key = (demo) => (demo ? `${SEEN_KEY}.demo` : SEEN_KEY);

/** The highest entry id this browser has seen, or null if it never opened the log. */
export function readSeen(storage, demo = false) {
  try {
    const v = storage?.getItem(key(demo));
    const n = v == null ? NaN : Number(v);
    return Number.isFinite(n) ? n : null;
  } catch {
    return null;
  }
}

export function writeSeen(storage, id, demo = false) {
  try {
    storage?.setItem(key(demo), String(id));
  } catch {
    /* private mode: the count resets with the page */
  }
}

export const latestId = (entries) => entries.reduce((m, e) => Math.max(m, e.id), 0);

/** What counts as seen once the first page has loaded: the stored mark, or for a
 *  browser without one everything that is there now, except the `fresh` newest
 *  entries (the demo: a few unread, so its bell shows what it does). `entries` are
 *  newest first. */
export function startSeen(seen, entries, fresh = 0) {
  if (seen != null) return seen;
  if (fresh > 0 && entries.length) return entries.length > fresh ? entries[fresh].id : entries.at(-1).id - 1;
  return latestId(entries);
}

/** Unread entries a browser sees the first time it opens the demo's map. */
export const DEMO_UNREAD = 5;

export function unreadCount(entries, seen) {
  if (seen == null) return 0;
  return entries.filter((e) => e.id > seen).length;
}

/** The number on the bell: '' for none, '99+' above 99. */
export function badge(count) {
  return !count ? '' : count > 99 ? '99+' : String(count);
}

// ---------------------------------------------------------------- list
/** Current entries + a newer or older page: unique by id, newest first, at most `max`. */
export function mergeEntries(current, incoming, max = MAX_KEEP) {
  const byId = new Map(current.map((e) => [e.id, e]));
  for (const e of incoming || []) byId.set(e.id, e);
  return [...byId.values()].sort((a, b) => b.id - a.id).slice(0, max);
}

/** groups: a Set of group names (state | config | ports) to show; site: a site id or null for all. */
export function filterEntries(entries, { groups = null, site = null } = {}) {
  return entries.filter((e) => (!groups || groups.has(groupOf(e.kind))) && (!site || e.site === site));
}

/** Local calendar day of a Unix time, 'YYYY-MM-DD'. */
export function localDay(ts) {
  const d = new Date(ts * 1000);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}

/** Newest-first entries → [{day, rel: 'today' | 'yesterday' | null, ts, entries}]. */
export function dayGroups(entries, now, dayOf = localDay) {
  const today = dayOf(now);
  const yesterday = dayOf(now - 86400);
  const out = [];
  for (const e of entries) {
    const day = dayOf(e.ts);
    let g = out[out.length - 1];
    if (!g || g.day !== day) {
      g = { day, rel: day === today ? 'today' : day === yesterday ? 'yesterday' : null, ts: e.ts, entries: [] };
      out.push(g);
    }
    g.entries.push(e);
  }
  return out;
}

/** One day's entries → rows. A device that went down at least `min` times that day
 *  becomes one "flaps" row (at its newest entry) that holds all its down / up entries:
 *  {type: 'flaps', node, name, site, count, downtime_s, ts, id, entries}; everything
 *  else stays {type: 'entry', entry}. */
export function foldFlaps(entries, min = 3) {
  const downs = new Map();
  for (const e of entries) if (e.kind === 'down' && e.node) downs.set(e.node, (downs.get(e.node) || 0) + 1);
  const rows = [];
  const folded = new Map();
  for (const e of entries) {
    const flapping = (e.kind === 'down' || e.kind === 'up') && e.node && downs.get(e.node) >= min;
    if (!flapping) {
      rows.push({ type: 'entry', entry: e });
      continue;
    }
    let row = folded.get(e.node);
    if (!row) {
      row = { type: 'flaps', node: e.node, name: e.params?.name || e.node, site: e.site, count: downs.get(e.node),
        downtime_s: 0, ts: e.ts, id: e.id, entries: [] };
      folded.set(e.node, row);
      rows.push(row);
    }
    row.entries.push(e);
    if (e.kind === 'up' && Number.isFinite(e.params?.duration_s)) row.downtime_s += e.params.duration_s;
  }
  return rows;
}

/** How long ago: {key: 'now' | 'min' | 'h' | 'time', n}. 'time' = show the clock time. */
export function relTime(ts, now) {
  const s = Math.max(0, now - ts);
  if (s < 60) return { key: 'now', n: 0 };
  if (s < 3600) return { key: 'min', n: Math.floor(s / 60) };
  if (s < 6 * 3600) return { key: 'h', n: Math.floor(s / 3600) };
  return { key: 'time', n: 0 };
}

/** A duration in words: "45 seconds", "12 minutes", "3 hours", "2 days". */
export function duration(seconds, locale = 'en') {
  const s = seconds == null ? NaN : Number(seconds);
  if (!Number.isFinite(s) || s < 0) return '';
  const [value, unit] = s >= 2 * 86400 ? [Math.floor(s / 86400), 'day'] : s >= 3600 ? [Math.floor(s / 3600), 'hour']
    : s >= 60 ? [Math.floor(s / 60), 'minute'] : [Math.round(s), 'second'];
  return new Intl.NumberFormat(locale, { style: 'unit', unit, unitDisplay: 'long' }).format(value);
}

/** The i18n key and parameters of one entry's sentence. `t` translates the codes
 *  inside (link kinds, device types, monitors); `nameOf(id)` gives a parent's
 *  current name when the entry has none. */
export function entryText(e, { t = (k) => k, locale = 'en', nameOf = (id) => id } = {}) {
  const p = { ...(e.params || {}) };
  p.name = p.name || (e.node ? nameOf(e.node) : '');
  let k = e.kind;
  switch (e.kind) {
    case 'up':
      if (Number.isFinite(p.duration_s)) { k = 'up_after'; p.duration = duration(p.duration_s, locale); }
      break;
    case 'reboot':
      if (Number.isFinite(p.previous_uptime_s)) { k = 'reboot_after'; p.duration = duration(p.previous_uptime_s, locale); }
      break;
    case 'absent_long':
      p.duration = duration((p.days || 0) * 86400, locale);
      break;
    case 'integration_down':
    case 'integration_up':
      p.service = t(`integration.${p.integration}`);
      if (p.reason) p.reason = t(`reason.${p.reason}`, { integration: p.service });
      if (Number.isFinite(p.duration_s)) { k = 'integration_up_after'; p.duration = duration(p.duration_s, locale); }
      break;
    case 'unwatched':
      p.reason = t(`reason.${p.reason}`, { entity: p.entity });
      break;
    case 'node_added':
      p.parent = p.parent_name || (p.parent ? nameOf(p.parent) : '');
      if (!p.parent) k = 'node_added_root';
      break;
    case 'node_moved':
      p.from = p.from_name || (p.from_parent ? nameOf(p.from_parent) : '');
      p.to = p.to_name || (p.to_parent ? nameOf(p.to_parent) : '');
      break;
    case 'node_type_changed':
      p.from = t(`node_type.${p.from}`);
      p.to = t(`node_type.${p.to}`);
      break;
    case 'link_changed':
      p.from = t(`link.${p.from}`);
      p.to = t(`link.${p.to}`);
      break;
    case 'monitor_changed':
      p.from = t(`monitor.${p.from || 'none'}`);
      p.to = t(`monitor.${p.to || 'none'}`);
      break;
    case 'socket_changed':
      p.parent = p.parent_name || '';
      if (p.to == null) k = 'socket_auto';
      break;
    case 'weekly_summary':
      p.availability = p.availability == null ? '–'
        : new Intl.NumberFormat(locale, { maximumFractionDigits: 1 }).format(p.availability);
      p.outages = p.outages ?? 0;
      if (p.period === 'manual') k = 'weekly_summary_manual';
      break;
    case 'client_new':
      // no name of its own: the vendor, else the hardware address
      p.name = e.params?.name || p.vendor || p.mac || p.ip;
      p.parent = p.parent_name || (p.parent ? nameOf(p.parent) : '');
      if (!p.parent) k = 'client_new_root';
      break;
    case 'ports_opened':
    case 'ports_closed':
      p.count = (p.ports || []).length;
      p.ports = (p.ports || []).join(', ');
      break;
    default:
  }
  return { key: `log.kind.${k}`, params: p };
}
