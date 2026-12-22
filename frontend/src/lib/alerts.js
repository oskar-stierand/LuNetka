// Pure helpers for the Alerts tab in Settings (tested with node --test).
//
// Config (`draft.alerts`, saved with the main Save button):
//   {channels: [...], failures, recovery, reboot, exclude: [node ids], language, ha_service, verify_tls}
// Channel credentials (secrets.yaml, saved with the tab's own button):
//   {ntfy: {url, token}, telegram: {bot_token, chat_id}, webhook: {url}}

export const ALERT_CHANNELS = ['ntfy', 'telegram', 'home_assistant', 'webhook'];

export const defaultAlerts = () => ({ channels: [], failures: 3, recovery: true, reboot: true, exclude: [], verify_tls: true });

/** The settings with every default filled in (old configs have no `alerts`). */
export const withDefaults = (alerts) => ({ ...defaultAlerts(), ...(alerts || {}) });

/** Channels list with `ch` on or off, kept in the canonical order. */
export function setChannel(channels, ch, on) {
  const set = new Set(channels || []);
  if (on) set.add(ch);
  else set.delete(ch);
  return ALERT_CHANNELS.filter((c) => set.has(c));
}

/** Devices that can alert: those with a monitor (static devices never do). */
export const monitoredNodes = (nodes) => (nodes || []).filter((n) => n.monitor);

/** `exclude` with node `id` alerting (on) or not; unknown ids are dropped. */
export function setNodeAlert(exclude, nodes, id, on) {
  const ids = new Set((nodes || []).map((n) => n.id));
  const set = new Set((exclude || []).filter((x) => ids.has(x)));
  if (on) set.delete(id);
  else set.add(id);
  return [...set];
}

/** Settings ready to save: unknown excluded ids dropped, empty values left out. */
export function cleanAlerts(alerts, nodes) {
  const a = withDefaults(alerts);
  const ids = new Set((nodes || []).map((n) => n.id));
  const out = { channels: a.channels, failures: Number(a.failures) || 3, recovery: !!a.recovery, reboot: a.reboot !== false,
    exclude: (a.exclude || []).filter((x) => ids.has(x)), verify_tls: !!a.verify_tls,
    weekly_summary: !!a.weekly_summary };
  if (a.language) out.language = a.language;
  const svc = (a.ha_service || '').trim();
  if (svc) out.ha_service = svc;
  return out;
}

/** Form values → PUT /api/admin/secrets `alerts`: empty fields keep the saved value
 *  (null); `clear` lists "channel.field" entries to remove (""). */
export function secretsPayload(form, clear = []) {
  const fields = { ntfy: ['url', 'token'], telegram: ['bot_token', 'chat_id'], webhook: ['url'] };
  const out = {};
  for (const [ch, keys] of Object.entries(fields)) {
    out[ch] = {};
    for (const k of keys) {
      const v = (form?.[ch]?.[k] || '').trim();
      out[ch][k] = clear.includes(`${ch}.${k}`) ? '' : v || null;
    }
  }
  return out;
}

/** Roughly how long until a device counts as down: failures × check interval. */
export const downAfterSeconds = (failures, refreshSeconds) => (Number(failures) || 0) * (Number(refreshSeconds) || 0);
