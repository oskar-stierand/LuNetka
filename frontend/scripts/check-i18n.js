// Compare every locale with en.json: report missing and extra keys, and strings
// whose {placeholders} differ from the English ones. Exit 1 on any difference.
import { readFileSync, readdirSync } from 'node:fs';

const dir = new URL('../src/locales/', import.meta.url);
const flat = (o, p = '') =>
  Object.entries(o).flatMap(([k, v]) => (v && typeof v === 'object' ? flat(v, `${p}${k}.`) : [[`${p}${k}`, v]]));
const load = (f) => new Map(flat(JSON.parse(readFileSync(new URL(f, dir), 'utf8'))));
const params = (s) => [...String(s).matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort().join(',');

const base = load('en.json');
let failed = false;
for (const file of readdirSync(dir).filter((f) => f.endsWith('.json') && f !== 'en.json').sort()) {
  const msgs = load(file);
  const missing = [...base.keys()].filter((k) => !msgs.has(k));
  const extra = [...msgs.keys()].filter((k) => !base.has(k));
  const wrong = [...base].filter(([k, v]) => msgs.has(k) && params(msgs.get(k)) !== params(v)).map(([k]) => k);
  if (missing.length || extra.length || wrong.length) failed = true;
  console.log(`${file}: ${missing.length} missing, ${extra.length} extra, ${wrong.length} placeholder mismatches`);
  missing.forEach((k) => console.log(`  - missing ${k}`));
  extra.forEach((k) => console.log(`  + extra   ${k}`));
  wrong.forEach((k) => console.log(`  ! placeholders differ in ${k}: ${msgs.get(k)}`));
}
process.exit(failed ? 1 : 0);
