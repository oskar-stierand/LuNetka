// Config change proposals of the AI assistant (backend/proposals.py). The backend
// sends the diff as data ({kind, node, fields: [{field, from, to}], …}); these pure
// helpers turn it into lines for the card and load a proposal into the Settings
// draft. The AI never saves: Settings shows the proposal as unsaved changes and the
// user presses Save. Tested with `npm test`.
import { withDefaults } from './alerts.js';
import { siteOf } from './editing.js';

const SIGNS = { add: '+', update: '~', remove: '−' };

/** "+", "~" or "−" for a change kind (add_node, update_site, remove_link, …). */
export const changeSign = (kind) => SIGNS[String(kind).split('_')[0]] || '~';

// field path → translation key of its label; link.kind, link.medium and the sockets speak for themselves
const FIELD_KEYS = {
  name: 'name', type: 'type', address: 'address', parent: 'parent', site: 'site', meta: 'meta', mac: 'mac',
  tailscale: 'tailscale', pangolin: 'pangolin', hub: 'hub', snmp: 'snmp', iperf3: 'iperf3', dhcp: 'dhcp', always_on: 'always_on', dynamic_ip: 'dynamic_ip', may_leave: 'may_leave',
  'monitor.type': 'monitor',
  'ports.lan': 'ports_lan', 'ports.sfp': 'ports_sfp', 'ports.wan': 'ports_wan', 'link.label': 'link_label', 'link.port': 'link_port', 'link.mesh': 'mesh',
  position: 'position', width: 'width',
};

function fieldLabel(path, t) {
  if (FIELD_KEYS[path]) return t(`proposal.field.${FIELD_KEYS[path]}`);
  const [head, ...rest] = path.split('.');
  if (head === 'monitor') return `${t('proposal.field.monitor')} · ${rest.join('.')}`;
  if (head === 'fields') return rest.join('.');
  return path;
}

function fieldValue(path, v, { t, nameOf }) {
  if (v === null || v === undefined || v === '') return '—';
  if (path === 'parent' || path === 'site') return nameOf(v);
  if (path === 'type') return t(`node_type.${v}`);
  if (path === 'monitor.type') return t(`monitor.${v}`);
  if (path === 'link.kind') return t(`link.${v}`);
  if (path === 'position') return t(v === 'bottom' ? 'settings.position_bottom' : 'settings.position_top');
  if (typeof v === 'boolean') return t(v ? 'common.yes' : 'common.no');
  if (typeof v === 'object') return JSON.stringify(v);
  return String(v);
}

/** One changed field as text: "Wi-Fi → cable", "socket 3", "Address: 10.0.0.5 → 10.0.0.6". */
export function fieldText(f, ctx) {
  const { t } = ctx;
  if (f.field === 'link.socket') {
    return f.to == null ? t('proposal.no_socket') : t('proposal.socket', { socket: f.to });
  }
  if (f.field === 'link.uplink_socket') {
    return f.to == null ? t('proposal.no_uplink_socket') : t('proposal.uplink_socket', { socket: f.to });
  }
  // no medium = copper, which is what "cable" is called
  if (f.field === 'link.medium') return `${t(`link.${f.from || 'cable'}`)} → ${t(`link.${f.to || 'cable'}`)}`;
  const from = fieldValue(f.field, f.from, ctx);
  const to = fieldValue(f.field, f.to, ctx);
  // a link without `kind` is a cable
  const shown = f.field === 'link.kind' && f.from == null ? t('link.cable') : from;
  const value = f.from == null && f.field !== 'link.kind' ? to : `${shown} → ${to}`;
  return f.field === 'link.kind' ? value : `${fieldLabel(f.field, t)}: ${value}`;
}

/**
 * A change as one line: {sign, text}. ctx: {t(key, params), names: {id: name}}.
 * "+ add Printer (192.168.0.50) under Switch, socket 7, Ping"
 * "~ Apple TV: Wi-Fi → cable (copper), socket 3"
 * "− remove Camera"
 */
export function changeLine(c, { t = (k) => k, names = {} } = {}) {
  const nameOf = (id) => names[id] || id;
  const ctx = { t, nameOf };
  const sign = changeSign(c.kind);
  switch (c.kind) {
    case 'add_node': {
      const details = [];
      if (c.parent) details.push(t('proposal.under', { parent: nameOf(c.parent) }));
      else if (c.site) details.push(t('proposal.in_site', { site: nameOf(c.site) }));
      if (c.link && c.link !== 'cable') details.push(t(`link.${c.link}`));
      if (c.socket != null) details.push(t('proposal.socket', { socket: c.socket }));
      details.push(t(`monitor.${c.monitor || 'none'}`));
      const head = t('proposal.add_node', { name: c.name || c.node }) + (c.address ? ` (${c.address})` : '');
      return { sign, text: `${head} ${details.join(', ')}` };
    }
    case 'update_node':
    case 'update_site': {
      const who = c.name || c.node || c.site;
      // where it is plugged in reads first: "NAS: Connected to: Switch → Router, cable → Wi-Fi"
      const first = (f) => (f.field === 'parent' || f.field === 'site' ? 0 : 1);
      const fields = [...(c.fields || [])].sort((a, b) => first(a) - first(b));
      return { sign, text: `${who}: ${fields.map((f) => fieldText(f, ctx)).join(', ')}` };
    }
    case 'remove_node':
      return { sign, text: t('proposal.remove_node', { name: c.name || c.node }) };
    case 'add_site':
      return { sign, text: t('proposal.add_site', { name: c.name || c.site }) };
    case 'remove_site':
      return { sign, text: t('proposal.remove_site', { name: c.name || c.site }) };
    case 'add_link':
    case 'remove_link':
      return { sign, text: t(`proposal.${c.kind}`, { a: nameOf(c.a), b: nameOf(c.b), kind: t(`link.${c.link}`) }) };
    default:
      return { sign, text: String(c.kind) };
  }
}

/** Device ids a proposal adds or changes (marked in Settings). */
export function changedNodes(changes) {
  return new Set((changes || []).filter((c) => c.kind === 'add_node' || c.kind === 'update_node').map((c) => c.node));
}

/** Locations whose cards Settings opens for review: the sites of added and changed
 *  devices (in the proposed config) and the changed locations. */
export function affectedSites(changes, config) {
  const nodes = config?.nodes || [];
  const out = new Set();
  for (const c of changes || []) {
    if (c.node && c.kind !== 'remove_node') {
      const s = siteOf(nodes, c.node);
      if (s) out.add(s);
    } else if (c.site && c.kind !== 'remove_site') out.add(c.site);
  }
  return [...out];
}

/**
 * What Settings loads for a proposal. `view`: GET /api/admin/assistant/proposals/<id>;
 * `current`: GET /api/admin/config (the saved config, for the conflict check on Save).
 * Returns {draft, loadedJson} for an open proposal, else {state} (outdated, saved,
 * discarded, superseded): nothing is loaded and the saved config stays the draft.
 */
export function draftFromProposal(view, current) {
  if (!view || view.state !== 'open') return { state: view?.state || 'expired' };
  const draft = structuredClone(view.config);
  draft.links ||= [];
  draft.sites ||= [];
  draft.nodes ||= [];
  draft.alerts = withDefaults(draft.alerts);
  return { draft, loadedJson: JSON.stringify(current?.config ?? null) };
}

/** The card's state: the server's, unless this tab saved it from Settings. A missing
 *  proposal (server restart, TTL) is "expired". */
export function cardState(serverState, savedHere) {
  if (savedHere) return 'saved';
  return serverState || 'expired';
}

const SAVED_KEY = 'lunetka.proposals.saved';

/** Ids of proposals saved from Settings in this tab (sessionStorage). */
export function savedProposals(storage) {
  try { return new Set(JSON.parse(storage?.getItem(SAVED_KEY)) || []); } catch { return new Set(); }
}

export function markProposalSaved(storage, id) {
  const ids = [...savedProposals(storage), id].slice(-50);
  storage?.setItem(SAVED_KEY, JSON.stringify(ids));
}

/** The assistant panel's conversation id (its sessionStorage, see AssistantPanel). */
export function storedConversation(storage) {
  try { return JSON.parse(storage?.getItem('lunetka.assistant'))?.conversation || null; } catch { return null; }
}
