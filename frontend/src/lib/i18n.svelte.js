// Tiny i18n: JSON message catalogs + a reactive current language.
//
// Language precedence: the user's choice (saved in localStorage) → the
// config's `language` → the browser's languages → English.
// Adding a language: create src/locales/<code>.json (copy en.json), add it to
// LANGUAGES below and to `LANGUAGES` in backend/schema.py. `npm run check:i18n`
// reports missing or extra keys.
import en from '../locales/en.json';
import cs from '../locales/cs.json';
import de from '../locales/de.json';
import es from '../locales/es.json';
import fr from '../locales/fr.json';
import it from '../locales/it.json';
import pl from '../locales/pl.json';
import hu from '../locales/hu.json';
import fi from '../locales/fi.json';
import nb from '../locales/nb.json';
import ja from '../locales/ja.json';
import zh from '../locales/zh.json';

// Each language under its own name, so people find theirs.
export const LANGUAGES = [
  { code: 'en', name: 'English', locale: 'en-GB' },
  { code: 'cs', name: 'Čeština', locale: 'cs-CZ' },
  { code: 'de', name: 'Deutsch', locale: 'de-DE' },
  { code: 'es', name: 'Español', locale: 'es-ES' },
  { code: 'fr', name: 'Français', locale: 'fr-FR' },
  { code: 'it', name: 'Italiano', locale: 'it-IT' },
  { code: 'hu', name: 'Magyar', locale: 'hu-HU' },
  { code: 'nb', name: 'Norsk', locale: 'nb-NO' },
  { code: 'pl', name: 'Polski', locale: 'pl-PL' },
  { code: 'fi', name: 'Suomi', locale: 'fi-FI' },
  { code: 'ja', name: '日本語', locale: 'ja-JP' },
  { code: 'zh', name: '中文（简体）', locale: 'zh-CN' },
];
const MESSAGES = { en, cs, de, es, fr, it, hu, nb, pl, fi, ja, zh };
// browser tags that mean a language we have under another code
const ALIASES = { no: 'nb', nn: 'nb' };
const STORAGE_KEY = 'lunetka.lang';
const FALLBACK = 'en';

export const i18n = $state({ lang: FALLBACK });

const supported = (code) => (code && MESSAGES[code] ? code : null);

function savedLanguage() {
  try {
    return supported(localStorage.getItem(STORAGE_KEY));
  } catch {
    return null;
  }
}

function browserLanguage() {
  for (const tag of navigator.languages || [navigator.language]) {
    const two = String(tag || '').slice(0, 2).toLowerCase();
    const code = supported(ALIASES[two] || two);
    if (code) return code;
  }
  return null;
}

function apply(code) {
  i18n.lang = code;
  document.documentElement.lang = code;
}

/** Pick the language on startup; call again once the config (and its `language`) is known. */
export function initLanguage(configLanguage) {
  apply(savedLanguage() || supported(configLanguage) || browserLanguage() || FALLBACK);
}

/** Explicit choice from the language switcher; remembered in this browser. */
export function setLanguage(code) {
  if (!supported(code)) return;
  apply(code);
  try {
    localStorage.setItem(STORAGE_KEY, code);
  } catch {
    /* private mode: choice lasts for this page only */
  }
}

export function locale() {
  return LANGUAGES.find((l) => l.code === i18n.lang)?.locale || 'en-GB';
}

const lookup = (messages, key) => key.split('.').reduce((o, k) => (o == null ? o : o[k]), messages);

/** Translate `key` ("section.name"), interpolating {params}. Falls back to English, then to the key. */
export function t(key, params = {}) {
  let msg = lookup(MESSAGES[i18n.lang], key);
  if (typeof msg !== 'string') msg = lookup(MESSAGES[FALLBACK], key);
  if (typeof msg !== 'string') return key;
  return msg.replace(/\{(\w+)\}/g, (m, name) => (params[name] ?? m));
}

/** Has this key a translation (in the current language or English)? */
export function has(key) {
  return typeof lookup(MESSAGES[i18n.lang], key) === 'string' || typeof lookup(MESSAGES[FALLBACK], key) === 'string';
}
