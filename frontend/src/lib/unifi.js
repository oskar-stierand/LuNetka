// UniFi check and UniFi discovery data (backend/discovery.py unifi_summary:
// model, short_model, hostname, firmware, uptime in seconds) made readable.
// Pure functions — tested with `npm test`.

/** "BZ.mt7621_6.7.57+15670.260722.0519" → "6.7.57" (the version people know);
 * the whole string when it has no x.y.z in it. */
export function firmwareVersion(fw) {
  const s = String(fw ?? '').trim();
  return s.match(/\d+\.\d+\.\d+(?:\.\d+)?/)?.[0] || s;
}

/** Uptime in seconds → "33 days" / "20 hours" / "5 minutes", in the given
 * locale (Intl unit names, so no translation strings are needed). Days from
 * two days on, hours from one hour on. */
export function humanUptime(seconds, locale = 'en') {
  const s = Number(seconds);
  if (!Number.isFinite(s) || s < 0) return '';
  const [value, unit] = s >= 2 * 86400 ? [Math.floor(s / 86400), 'day']
    : s >= 3600 ? [Math.floor(s / 3600), 'hour'] : [Math.floor(s / 60), 'minute'];
  return new Intl.NumberFormat(locale, { style: 'unit', unit, unitDisplay: 'long' }).format(value);
}

/** "UAP-nanoHD (U7NHD)", or whichever of the two is known. */
export function modelText(p) {
  const { model, short_model: short } = p || {};
  if (model && short && short !== model) return `${model} (${short})`;
  return model || short || '';
}

/** The last reboot of a device with a UniFi check: its boot time from the
 * current uptime, and — when the history recorded that reboot (same boot,
 * within `slack` seconds) — how long it had been running before.
 * {at, previous_uptime} (Unix seconds) or null without an uptime. */
export function lastReboot(uptime, updated, recorded = null, slack = 120) {
  if (!Number.isFinite(Number(uptime)) || !Number.isFinite(Number(updated))) return recorded || null;
  const at = Math.round(Number(updated) - Number(uptime));
  const same = recorded && Math.abs(recorded.at - at) <= slack;
  return { at, previous_uptime: same ? recorded.previous_uptime ?? null : null };
}
