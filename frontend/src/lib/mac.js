// MAC addresses (backend/macs.py, `Node.mac`). Pure helpers, tested with `npm test`.

/** 'aa-bb-cc-dd-ee-ff', 'aabb.ccdd.eeff', 'AA:BB:…' → 'aa:bb:cc:dd:ee:ff' (the stored form);
 *  null when it is not a 48-bit MAC address. */
export function normalizeMac(value) {
  const h = String(value ?? '').replace(/[:\-.\s]/g, '').toLowerCase();
  if (!/^[0-9a-f]{12}$/.test(h)) return null;
  return h.match(/../g).join(':');
}

/** The way a MAC is shown: upper case with colons ('AA:BB:CC:DD:EE:FF'); '' when invalid. */
export function formatMac(value) {
  return normalizeMac(value)?.toUpperCase() ?? '';
}

/** A random ("private") address: the locally administered bit of the first byte is set. */
export function isPrivateMac(value) {
  const m = normalizeMac(value);
  return !!m && (parseInt(m.slice(0, 2), 16) & 0x02) !== 0;
}

/** The MAC row of the detail drawer from status[id].mac ({mac, vendor, private, source}),
 *  else the config's `node.mac` (before the first poll): {mac, vendor, private} or null (no row). */
export function macRow(node, status) {
  const s = status?.mac;
  const mac = formatMac(s?.mac || node?.mac);
  if (!mac) return null;
  return { mac, vendor: s?.mac && formatMac(s.mac) === mac ? s.vendor || null : null, private: isPrivateMac(mac) };
}

/** The value typed into the device form: '' (none), the stored form, or null (invalid). */
export function cleanMacInput(value) {
  const s = String(value ?? '').trim();
  return s ? normalizeMac(s) : '';
}
