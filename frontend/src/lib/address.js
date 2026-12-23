// Devices whose IP address changes (backend/addresses.py, status[id].address):
//   {current, configured}       followed by itself: checked at `current`
//   {offer: {address, at}}      found at another address: the user decides
//   {other: {mac, vendor, …}}   another device answers at its address
// Pure helpers, tested with `npm test`.

const same = (a, b) => String(a ?? '').trim().toLowerCase() === String(b ?? '').trim().toLowerCase();

/** The new address waiting for the user's answer, or null. */
export const offerOf = (status) => status?.address?.offer?.address || null;

/** The offer a change log entry is about, while it still waits: only the newest one
 *  can be answered from the log. */
export function pendingOffer(entry, status) {
  const to = entry?.kind === 'address_found' ? offerOf(status?.[entry.node]) : null;
  return to && to === entry.params?.to ? to : null;
}

/** Where the device is now, and (followed devices) what the config says. */
export const addressNow = (node, status) => ({
  address: status?.address?.current || node?.address || '',
  configured: status?.address?.current ? node?.address || status.address.configured : null,
});

/** A config node at another address, with its check (the same as `with_address` in the backend). */
export function withAddress(node, address) {
  const out = { ...node, address };
  const m = node.monitor;
  if (!m) return out;
  if (m.target && same(m.target, node.address)) out.monitor = { ...m, target: address };
  if (m.type === 'http' && m.url) {
    try {
      const host = new URL(m.url).hostname;
      if (same(host, node.address)) out.monitor = { ...m, url: m.url.replace(host, address) };
    } catch { /* not a URL: left alone */ }
  }
  return out;
}
