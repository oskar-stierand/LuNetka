// The network review (backend/review.py): findings come as codes with ids and
// numbers; these pure helpers turn them into translation keys and params.
// Tested with `npm test`.
import { formatMbit } from './linkspeed.js';
import { duration } from './netlog.js';

export const SEVERITIES = ['problem', 'warning', 'info'];

/** Findings grouped by severity, most severe first; empty groups left out. */
export function groupFindings(findings) {
  return SEVERITIES.map((severity) => ({ severity, items: (findings || []).filter((f) => f.severity === severity) }))
    .filter((g) => g.items.length);
}

/** Translation key of a finding's text (`review.code.*`). A stationary device on
 *  Wi-Fi with devices behind it gets the longer text. */
export function findingKey(f) {
  if (f.code === 'wifi_stationary' && f.params?.count > 0) return 'review.code.wifi_stationary_parent';
  return `review.code.${f.code}`;
}

/**
 * Params for the finding's text: device and site names looked up by id (the
 * backend sends no names), speeds formatted, device types translated.
 * ctx: {nameOf(id), siteName(id), t(key), num(n): a number in the UI language, locale}
 */
export function findingParams(f, { nameOf = (id) => id, siteName = (id) => id, t = (k) => k, num = String,
  locale = 'en' } = {}) {
  const p = f.params || {};
  const nodes = f.nodes || [];
  const out = { ...p, name: nodes[0] ? nameOf(nodes[0]) : '' };
  if (p.type) out.type = t(`node_type.${p.type}`);
  if (f.code === 'frequent_outages') out.always_on = t('settings.always_on'); // the switch the text names
  if (p.site) out.site = siteName(p.site);
  if (p.mbit != null) out.speed = formatMbit(p.mbit);
  if (p.expected_mbit != null) out.expected = formatMbit(p.expected_mbit);
  if (f.code === 'slow_link_parent' && nodes[1]) out.parent = nameOf(nodes[1]);
  if (p.availability != null) out.availability = num(p.availability);
  // repeated outages (backend/outages.py)
  if (p.hour != null) out.time = `${String(p.hour).padStart(2, '0')}:${String(p.minute ?? 0).padStart(2, '0')}`;
  if (p.down_s != null) out.down = duration(p.down_s, locale);
  if (p.longest_s != null) out.longest = duration(p.longest_s, locale);
  if (f.code === 'outages_common_parent') out.devices_list = nodes.slice(1).map(nameOf).join(', ');
  return out;
}

/** Which devices to list as links under a finding. The device the text is
 *  about leads; for "unmonitored" all of them are the subject. */
export function findingDevices(f) {
  return [...new Set(f.nodes || [])];
}

/** Counts per severity, for the panel's summary line. */
export function severityCounts(findings) {
  const out = { problem: 0, warning: 0, info: 0 };
  for (const f of findings || []) if (f.severity in out) out[f.severity] += 1;
  return out;
}
