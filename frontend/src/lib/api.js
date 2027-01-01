// Thin fetch wrapper for the LuNetka API.
// Mutating requests carry `X-LuNetka: 1` (required by the backend as CSRF protection).

import { ndjsonSplitter } from './assistant.js';
import { demoPath } from './demo.js';

// Demo mode (lib/demo.js): map requests go to /api/demo/* while this is on.
let demo = false;
export function setDemo(on) {
  demo = !!on;
}

export class ApiError extends Error {
  constructor(status, body) {
    super(body?.error || body?.detail || `HTTP ${status}`);
    this.status = status;
    this.body = body || {};
    this.issues = body?.issues || [];
  }
}

async function request(method, path, body) {
  const opts = { method, cache: 'no-store', headers: {} };
  if (method !== 'GET') opts.headers['X-LuNetka'] = '1';
  if (body !== undefined) {
    opts.headers['Content-Type'] = 'application/json';
    opts.body = JSON.stringify(body);
  }
  const r = await fetch(path.replace(/^\//, ''), opts);
  let data = null;
  try {
    data = await r.json();
  } catch {
    /* empty or non-JSON body */
  }
  if (!r.ok) throw new ApiError(r.status, data);
  return data;
}

/**
 * One AI assistant turn (POST, streamed NDJSON). Calls `onEvent` for every event
 * ({type: conversation|text|tool|done|error, …}); resolves when the stream ends.
 * `signal` (AbortController) stops it.
 */
async function assistantChat(body, onEvent, signal) {
  const r = await fetch('api/admin/assistant/chat', {
    method: 'POST', cache: 'no-store', signal,
    headers: { 'X-LuNetka': '1', 'Content-Type': 'application/json' }, body: JSON.stringify(body),
  });
  if (!r.ok) {
    let data = null;
    try { data = await r.json(); } catch { /* not JSON */ }
    throw new ApiError(r.status, data);
  }
  const split = ndjsonSplitter();
  const reader = r.body.getReader();
  const decoder = new TextDecoder();
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    split.push(decoder.decode(value, { stream: true })).forEach(onEvent);
  }
  split.end().forEach(onEvent);
}

export const api = {
  assistantChat,
  proposal: (id, conversation) =>
    request('GET', `/api/admin/assistant/proposals/${encodeURIComponent(id)}?conversation=${encodeURIComponent(conversation || '')}`),
  discardProposal: (id, conversation) =>
    request('DELETE', `/api/admin/assistant/proposals/${encodeURIComponent(id)}?conversation=${encodeURIComponent(conversation || '')}`),
  config: () => request('GET', demoPath('/api/config', demo)),
  status: () => request('GET', demoPath('/api/status', demo)),
  history: (id, range) =>
    request('GET', demoPath(`/api/history/${encodeURIComponent(id)}?range=${encodeURIComponent(range)}`, demo)),
  // several nodes in one answer: {range, nodes: {id: the same as history()}}
  historyMany: (ids, range) =>
    request('GET', demoPath(`/api/history?range=${encodeURIComponent(range)}${ids.map((i) => `&id=${encodeURIComponent(i)}`).join('')}`, demo)),
  auth: () => request('GET', '/api/auth'),
  setupPassword: (password) => request('POST', '/api/setup/password', { password }),
  login: (password, remember = true) => request('POST', '/api/login', { password, remember }),
  // forgotten password: the code goes only to the server log (and DATA_DIR), never to the browser
  requestReset: () => request('POST', '/api/password-reset'),
  confirmReset: (code, password) => request('POST', '/api/password-reset/confirm', { code, password }),
  logoutOthers: () => request('POST', '/api/admin/logout-others'),
  logout: () => request('POST', '/api/logout'),
  adminConfig: () => request('GET', '/api/admin/config'),
  // source: where the save came from, for the change log (settings | assistant | wizard | rename | map)
  saveConfig: (config, source = 'settings') =>
    request('PUT', `/api/admin/config?source=${encodeURIComponent(source)}`, config),
  check: (node) => request('POST', '/api/admin/check', { node }),
  secrets: () => request('GET', '/api/admin/secrets'),
  saveSecrets: (data) => request('PUT', '/api/admin/secrets', data),
  testIntegration: (data) => request('POST', '/api/admin/integrations/test', data),
  testAlert: (data) => request('POST', '/api/admin/alerts/test', data),
  changePassword: (current, next) => request('POST', '/api/admin/password', { current, new: next }),
  subnets: (addresses = []) =>
    request('GET', `/api/admin/discover/subnets?${addresses.filter(Boolean).map((a) => `address=${encodeURIComponent(a)}`).join('&')}`),
  // `nodes`: the editor's unsaved map (Settings), so parents are suggested against the work in progress
  discoverClients: (refresh = false, nodes = null) => (nodes
    ? request('POST', '/api/admin/discover/clients', { refresh, nodes })
    : request('GET', `/api/admin/discover/clients${refresh ? '?refresh=true' : ''}`)),
  scanLan: (subnet, gateway, nodes = null) =>
    request('POST', '/api/admin/discover/lan', { subnet, gateway: gateway || null, ...(nodes ? { nodes } : {}) }),
  scanJob: (id) => request('GET', `/api/admin/discover/lan/${encodeURIComponent(id)}`),
  tailscaleDevices: () => request('GET', '/api/admin/discover/tailscale'),
  tailscaleMatches: () => request('GET', '/api/admin/tailscale/matches'),
  tailscalePair: (devices) => request('POST', '/api/admin/tailscale/pair', { devices }),
  reach: (subnet) => request('GET', `/api/admin/discover/reach?subnet=${encodeURIComponent(subnet)}`),
  // a device's new address (backend/addresses.py): {action: accept|dismiss, address} | {action: adopt, mac}
  answerAbsence: (id, body) => request('POST', `/api/admin/absent/${encodeURIComponent(id)}`, body), // {action: keep|remove}
  answerAddress: (id, body) => request('POST', `/api/admin/address/${encodeURIComponent(id)}`, body),
  siteWidth: (id, width) => request('PUT', `/api/admin/sites/${encodeURIComponent(id)}/width`, { width }),
  haEntities: (verifyTls = true) => request('GET', `/api/admin/integrations/home_assistant/entities?verify_tls=${verifyTls}`),
  pangolinSites: () => request('GET', '/api/admin/pangolin/sites'),
  ports: (id) => request('GET', `/api/admin/ports/${encodeURIComponent(id)}`),
  scanPorts: (id, mode) => request('POST', `/api/admin/ports/${encodeURIComponent(id)}`, { mode }),
  stopPorts: (id) => request('DELETE', `/api/admin/ports/${encodeURIComponent(id)}`),
  review: () => request('GET', demoPath('/api/admin/review', demo)),
  // the network change log, newest first: {after} = newer than that id, {before} = older
  changes: ({ after = null, before = null, limit = 200 } = {}) => {
    const q = new URLSearchParams({ limit: String(limit) });
    if (after != null) q.set('after', String(after));
    if (before != null) q.set('before', String(before));
    return request('GET', demoPath(`/api/admin/changes?${q}`, demo));
  },
  // repeated outages of the last 7 days (backend/outages.py), of all devices or one
  outages: (id = null) =>
    request('GET', demoPath(`/api/admin/outages${id ? `/${encodeURIComponent(id)}` : ''}`, demo)),
  // weekly summaries (backend/weekly.py); `language` only picks the demo's pre-written text
  summaries: (language = 'en') =>
    request('GET', demoPath(`/api/admin/summaries`, demo) + (demo ? `?language=${encodeURIComponent(language)}` : '')),
  summary: (id, language = 'en') =>
    request('GET', demoPath(`/api/admin/summaries/${encodeURIComponent(id)}`, demo)
      + (demo ? `?language=${encodeURIComponent(language)}` : '')),
  makeSummary: () => request('POST', '/api/admin/summaries'),
  summaryText: (id, language) => request('POST', `/api/admin/summaries/${encodeURIComponent(id)}/text`, { language }),
  iperf3: (id) => request('POST', `/api/admin/iperf3/${encodeURIComponent(id)}`),
  importConfig: (yaml, apply = false) => request('POST', '/api/admin/config/import', { yaml, apply }),
  // what the daily check for a newer version last saw (backend/updates.py)
  updateState: () => request('GET', '/api/admin/update'),
  exportUrl: 'api/admin/config/export',
};
