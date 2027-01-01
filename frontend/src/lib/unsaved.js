// What Settings has not saved yet: the list and the count for the save bar, and
// where a save error points. Pure functions — tested with `npm test`.
import { cleanAlerts, withDefaults } from './alerts.js';

// key order does not matter: a node cleaned by the form lists its keys in another order
const sorted = (k, v) => (v && typeof v === 'object' && !Array.isArray(v)
  ? Object.fromEntries(Object.keys(v).sort().map((key) => [key, v[key]])) : v);
/** A value as text that is equal for equal content, whatever the order of its keys. */
export const fingerprint = (v) => JSON.stringify(v, sorted);
const same = (a, b) => fingerprint(a) === fingerprint(b);

// values that fit on a line are shown as "before → after"; the rest only by their label
const NODE_VALUES = new Set(['name', 'type', 'parent', 'site', 'address', 'mac', 'meta', 'tailscale', 'pangolin']);
const NODE_LABELS = { name: 'common.name', type: 'wizard.site.type', parent: 'settings.connected_to', site: 'settings.site',
  address: 'wizard.site.address', mac: 'drawer.mac', tailscale: 'link.tailscale', pangolin: 'drawer.pangolin_site', monitor: 'drawer.monitor',
  link: 'wizard.site.link', ports: 'settings.section_ports', meta: 'settings.meta', fields: 'settings.fields', hub: 'settings.hub',
  snmp: 'settings.snmp', dhcp: 'settings.dhcp', iperf3: 'settings.iperf3', always_on: 'settings.always_on',
  dynamic_ip: 'settings.dynamic_ip', may_leave: 'settings.may_leave' };
const SITE_LABELS = { name: 'common.name', position: 'settings.position', width: 'proposal.field.width' };
const GENERAL = { title: 'wizard.welcome.name', language: 'settings.default_language', refresh_seconds: 'settings.refresh',
  absent_days: 'settings.absent_days' };

const text = (v) => (v === undefined || v === null ? '' : String(v));

/** The keys of one item that differ: [{key, labelKey, from?, to?, tr?}]. */
function fieldChanges(before, after, labels, values, names) {
  const out = [];
  for (const key of new Set([...Object.keys(before), ...Object.keys(after)])) {
    if (key === 'id' || same(before[key], after[key])) continue;
    const f = { key, labelKey: labels[key] || '' };
    if (values.has(key)) {
      f.from = text(before[key]);
      f.to = text(after[key]);
      if (key === 'type') f.tr = 'node_type.';
      if (names?.[key]) { f.from = names[key].before(f.from); f.to = names[key].after(f.to); }
    }
    out.push(f);
  }
  return out;
}

// The saved config spells out what the form leaves out: `hub: false`, `fields: {}`,
// `wan: 0`, a null. Those are the same device, so they are dropped before two are compared.
const OFF_IS_UNSET = new Set(['hub', 'snmp', 'dhcp', 'iperf3', 'mesh']); // not the three-state always_on, dynamic_ip, may_leave
const ZERO_IS_UNSET = new Set(['wan', 'sfp']); // port counts
function pruned(v) {
  if (Array.isArray(v)) return v.map(pruned);
  if (!v || typeof v !== 'object') return v;
  const out = {};
  for (const [k, raw] of Object.entries(v)) {
    const x = pruned(raw);
    if (x === undefined || x === null || x === '' || (x === false && OFF_IS_UNSET.has(k)) || (x === 0 && ZERO_IS_UNSET.has(k))) continue;
    if (typeof x === 'object' && !Array.isArray(x) && !Object.keys(x).length) continue;
    out[k] = x;
  }
  return out;
}

/** Items added, removed or changed between two lists of {id, name, ...}. */
function listChanges(what, before = [], after = [], labels, values, names) {
  const old = new Map(before.map((x) => [x.id, pruned(x)]));
  const out = [];
  for (const item of after) {
    const x = pruned(item);
    const was = old.get(x.id);
    if (!was) out.push({ what, op: 'added', id: x.id, name: x.name || x.id, fields: [] });
    else if (!same(was, x)) out.push({ what, op: 'changed', id: x.id, name: x.name || x.id, fields: fieldChanges(was, x, labels, values, names) });
    old.delete(x.id);
  }
  for (const x of old.values()) out.push({ what, op: 'removed', id: x.id, name: x.name || x.id, fields: [] });
  return out;
}

const links = (c) => (c?.links || []).map((l) => ({ ...l, label: l.label || undefined }));
const nameIn = (list) => { const m = new Map((list || []).map((x) => [x.id, x.name || x.id])); return (id) => m.get(id) || id; };

/**
 * What differs between the saved config and the draft, one item per thing to save:
 * {what: 'node'|'site', op: 'added'|'removed'|'changed', id, name, fields},
 * {what: 'links'}, {what: 'alerts'}, and {what: 'general', key, labelKey, from, to}.
 */
export function describeChanges(loaded, draft) {
  if (!draft) return [];
  const base = loaded || {};
  const names = { parent: { before: nameIn(base.nodes), after: nameIn(draft.nodes) },
    site: { before: nameIn(base.sites), after: nameIn(draft.sites) } };
  const out = [...listChanges('node', base.nodes, draft.nodes, NODE_LABELS, NODE_VALUES, names),
    ...listChanges('site', base.sites, draft.sites, SITE_LABELS, new Set(['name']))];
  if (!same(links(base), links(draft))) out.push({ what: 'links' });
  for (const [key, labelKey] of Object.entries(GENERAL)) {
    if ((base[key] ?? null) !== (draft[key] ?? null)) out.push({ what: 'general', key, labelKey, from: text(base[key]), to: text(draft[key]) });
  }
  // on unless switched off
  if ((base.update_check !== false) !== (draft.update_check !== false)) out.push({ what: 'general', key: 'update_check', labelKey: 'update.check' });
  if (!same(cleanAlerts(withDefaults(base.alerts), base.nodes || []), cleanAlerts(withDefaults(draft.alerts), draft.nodes || []))) out.push({ what: 'alerts' });
  return out;
}

/**
 * How many things differ between the saved config and the draft: each device and
 * location added, removed or changed counts once; extra links, each general value
 * and the alert rules count once each. 0 = nothing to save.
 */
export const countChanges = (loaded, draft) => describeChanges(loaded, draft).length;

// the form label of a node's field, by the first part of the path after nodes.<n>.
const FIELD_KEYS = { name: 'common.name', type: 'wizard.site.type', parent: 'settings.connected_to', site: 'settings.site',
  address: 'wizard.site.address', mac: 'settings.mac', tailscale: 'settings.tailscale', pangolin: 'settings.pangolin', monitor: 'drawer.monitor',
  link: 'wizard.site.link', ports: 'settings.ports_lan', meta: 'settings.meta', fields: 'settings.fields' };

/**
 * The device a save error is about: {id, name, field, labelKey} for a path like
 * "nodes.12.monitor.url" (the 13th node of the config that was sent), else null.
 */
export function issueTarget(path, config) {
  const m = /^nodes\.(\d+)(?:\.(.+))?$/.exec(String(path || ''));
  const node = m && config?.nodes?.[Number(m[1])];
  if (!node) return null;
  const field = m[2] || '';
  return { id: node.id, name: node.name || node.id, field, labelKey: FIELD_KEYS[field.split('.')[0]] || '' };
}
