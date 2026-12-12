// IDs in the config must match ^[a-z0-9][a-z0-9_-]{0,62}$ (backend/schema.py).

export function slugify(text, fallback = 'item') {
  const s = String(text || '')
    .normalize('NFD')
    .replace(/[̀-ͯ]/g, '') // strip accents: Chalupa Zelená → chalupa-zelena
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, 48);
  return /^[a-z0-9]/.test(s) ? s : fallback;
}

/** A slug of `text` that is not in `taken` (a Set, updated in place). */
export function uniqueId(text, taken, fallback = 'item') {
  const base = slugify(text, fallback);
  let id = base;
  for (let i = 2; taken.has(id); i++) id = `${base}-${i}`;
  taken.add(id);
  return id;
}

let counter = 0;
/** Stable key for list items in the UI (not stored in the config). */
export const key = () => `k${Date.now().toString(36)}${(counter++).toString(36)}`;
