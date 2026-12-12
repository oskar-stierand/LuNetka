// Compare every locale with en.json: report missing and extra keys. Exit 1 on any difference.
import { readFileSync, readdirSync } from 'node:fs';

const dir = new URL('../src/locales/', import.meta.url);
const flat = (o, p = '') =>
  Object.entries(o).flatMap(([k, v]) => (v && typeof v === 'object' ? flat(v, `${p}${k}.`) : [`${p}${k}`]));
const load = (f) => new Set(flat(JSON.parse(readFileSync(new URL(f, dir), 'utf8'))));

const base = load('en.json');
let failed = false;
for (const file of readdirSync(dir).filter((f) => f.endsWith('.json') && f !== 'en.json')) {
  const keys = load(file);
  const missing = [...base].filter((k) => !keys.has(k));
  const extra = [...keys].filter((k) => !base.has(k));
  if (missing.length || extra.length) failed = true;
  console.log(`${file}: ${missing.length} missing, ${extra.length} extra`);
  missing.forEach((k) => console.log(`  - missing ${k}`));
  extra.forEach((k) => console.log(`  + extra   ${k}`));
}
process.exit(failed ? 1 : 0);
