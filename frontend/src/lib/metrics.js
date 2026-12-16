// Helpers for the Prometheus box in Settings → General (MetricsForm.svelte).

/**
 * The address Prometheus should scrape, from the page's own address: works at
 * the root and under a reverse-proxy subpath alike (`https://h/lunetka/#/settings`
 * → `https://h/lunetka/metrics`), like the API's relative URLs.
 * @param {string} href  location.href
 */
export function metricsUrl(href) {
  const u = new URL('metrics', href);
  u.hash = '';
  u.search = '';
  return u.href;
}

/**
 * The parts of a sample scrape config for that address.
 * @param {string} url  from metricsUrl()
 */
export function scrapeTarget(url) {
  const u = new URL(url);
  return { scheme: u.protocol.replace(':', ''), target: u.host, path: u.pathname };
}

/**
 * A random bearer token (32 bytes, base64url): typed into Prometheus once,
 * then the server keeps it and never sends it back.
 * @param {{getRandomValues: (a: Uint8Array) => Uint8Array}} [rng]
 */
export function newToken(rng = globalThis.crypto) {
  const bytes = rng.getRandomValues(new Uint8Array(32));
  let s = '';
  for (const b of bytes) s += String.fromCharCode(b);
  return btoa(s).replaceAll('+', '-').replaceAll('/', '_').replace(/=+$/, '');
}
