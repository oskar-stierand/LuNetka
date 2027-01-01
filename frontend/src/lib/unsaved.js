// What Settings has not saved yet: a count for the save bar, and where a save
// error points. Pure functions — tested with `npm test`.
import { cleanAlerts, withDefaults } from './alerts.js';

const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

/** Items added, removed or changed between two lists of {id, ...}. */
function listChanges(before = [], after = []) {
  const old = new Map(before.map((x) => [x.id, x]));
  let n = 0;
  for (const x of after) {
    if (!old.has(x.id)) n += 1;
    else if (!same(old.get(x.id), x)) n += 1;
    old.delete(x.id);
  }
  return n + old.size;
}

const links = (c) => (c?.links || []).map((l) => ({ ...l, label: l.label || undefined }));
const GENERAL = ['title', 'language', 'refresh_seconds', 'absent_days'];

/**
 * How many things differ between the saved config and the draft: each device and
 * location added, removed or changed counts once; extra links, each general value
 * and the alert rules count once each. 0 = nothing to save.
 */
export function countChanges(loaded, draft) {
  if (!draft) return 0;
  const base = loaded || {};
  let n = listChanges(base.nodes, draft.nodes) + listChanges(base.sites, draft.sites);
  if (!same(links(base), links(draft))) n += 1;
  for (const k of GENERAL) if ((base[k] ?? null) !== (draft[k] ?? null)) n += 1;
  if ((base.update_check !== false) !== (draft.update_check !== false)) n += 1; // on unless switched off
  if (!same(cleanAlerts(withDefaults(base.alerts), base.nodes || []), cleanAlerts(withDefaults(draft.alerts), draft.nodes || []))) n += 1;
  return n;
}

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
