// Renaming a device right in the detail drawer. Pure helpers, tested with `npm test`.

export const MAX_NAME = 80;

/**
 * Check a typed name against the current one.
 * → {ok: true, name} (trimmed, to save) | {ok: false, error: i18n key} | {ok: true, same: true} (nothing to do)
 */
export function checkName(value, current = '') {
  const name = String(value ?? '').replace(/\s+/g, ' ').trim();
  if (!name) return { ok: false, error: 'rename.empty' };
  if (name.length > MAX_NAME) return { ok: false, error: 'rename.too_long' };
  if (name === String(current ?? '').trim()) return { ok: true, same: true, name };
  return { ok: true, name };
}

/** A copy of the saved config with one node renamed; null when the node is gone. */
export function renamed(config, id, name) {
  if (!config?.nodes?.some((n) => n.id === id)) return null;
  return { ...config, nodes: config.nodes.map((n) => (n.id === id ? { ...n, name } : n)) };
}
