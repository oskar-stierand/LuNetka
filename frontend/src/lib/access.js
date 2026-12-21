// Admin access helpers (login page, forgotten password, Settings → Access):
// pure functions, tested by tests/access.test.js.

export const INSTALLS = ['truenas', 'docker', 'macos', 'homeassistant', 'manual'];

/** The reset code as the backend compares it: 'abcd efgh' → 'ABCDEFGH'. */
export function normalizeCode(text) {
  return String(text || '').toUpperCase().replace(/[^A-Z0-9]/g, '');
}

/** Tidy what is being typed into the code field: 'abcdefgh' → 'ABCD-EFGH' (8 characters at most). */
export function formatCodeInput(text) {
  const c = normalizeCode(text).slice(0, 8);
  return c.length > 4 ? `${c.slice(0, 4)}-${c.slice(4)}` : c;
}

export const codeComplete = (text) => normalizeCode(text).length === 8;

/** The i18n keys of what is wrong with a new password (empty: fine). */
export function newPasswordProblems(password, confirm, min = 8) {
  const out = [];
  if ((password || '').length < min) out.push('wizard.password.too_short');
  else if (password !== confirm) out.push('wizard.password.mismatch');
  return out;
}

/** The Home Assistant app opened from the network (not the HA panel) before any
 *  password exists: the first password is set in the panel, so the wizard and
 *  the "create password" page are replaced by a pointer there. */
export function needsHaPanel(auth) {
  return auth?.install === 'homeassistant' && !auth.ingress && !auth.password_set;
}

/** Where the reset code is for this kind of install: 'login.reset.where_<kind>'. */
export function whereKey(install) {
  return `login.reset.where_${INSTALLS.includes(install) ? install : 'manual'}`;
}

/** Seconds left of a lock that ends at `until` (ms), never negative. */
export function secondsLeft(until, now = Date.now()) {
  return Math.max(0, Math.ceil((until - now) / 1000));
}

/** Is Caps Lock on, from a keyboard event (false where the browser cannot tell). */
export function capsLockOn(event) {
  return !!event?.getModifierState?.('CapsLock');
}
