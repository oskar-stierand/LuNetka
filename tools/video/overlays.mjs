// The promo video's text overlays and end card, as transparent PNGs, through headless Chrome.
//
//   node tools/video/overlays.mjs --out OUT
//
// Writes OUT/<format>/<name>.png for format wide (1920×1080) and tall (1080×1920):
// cap-1 … cap-6 (the captions, see CAPTIONS), slate-1 … slate-3 (stand-ins for the
// AI-generated shots of people until the real clips exist) and end (the end card).
import { spawn } from 'node:child_process';
import { mkdtempSync, mkdirSync, rmSync, writeFileSync, readFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, resolve, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), '../..');
const CHROME = process.env.CHROME || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
const FORMATS = { wide: { w: 1920, h: 1080 }, tall: { w: 1080, h: 1920 } };

// where: 'center' over the people shots, 'low' over the app (a pill near the bottom)
export const CAPTIONS = [
  { text: 'Something just went down.', where: 'center' },
  { text: 'At home?', where: 'center' },
  { text: 'At work?', where: 'center' },
  { text: 'See your whole network. <b>Live.</b>', where: 'low' },
  { text: 'Know what broke — <b>and when.</b>', where: 'low' },
  { text: '<b>Just ask.</b>', where: 'low' },
];
const SLATES = ['Homelab at night', 'Student in a lecture hall', 'Sysadmin leaving the server room'];

const args = Object.fromEntries(process.argv.slice(2).reduce((acc, a, i, all) => {
  if (a.startsWith('--')) acc.push([a.slice(2), all[i + 1]?.startsWith('--') ? true : all[i + 1] ?? true]);
  return acc;
}, []));
if (!args.out) {
  console.error('usage: node tools/video/overlays.mjs --out OUT');
  process.exit(2);
}
const out = resolve(args.out);
const logo = readFileSync(join(ROOT, 'frontend/public/favicon.svg'), 'utf8');

const BASE_CSS = `
  * { margin: 0; box-sizing: border-box; }
  html, body { width: 100vw; height: 100vh; background: transparent; overflow: hidden;
    font-family: 'SF Pro Display', -apple-system, system-ui, sans-serif; color: #e6edf3;
    -webkit-font-smoothing: antialiased; }
  b { font-weight: 800; background: linear-gradient(135deg, #4aa8ff, #b36bff);
    -webkit-background-clip: text; background-clip: text; color: transparent; }
`;

function caption({ text, where }, fmt) {
  const tall = fmt === 'tall';
  if (where === 'center') {
    return `<style>${BASE_CSS}
      body { display: flex; align-items: center; justify-content: center; }
      p { font-size: ${tall ? 92 : 96}px; font-weight: 800; letter-spacing: -0.02em; text-align: center;
        padding: 0 60px; line-height: 1.05; text-shadow: 0 4px 30px rgba(0,0,0,.65), 0 2px 6px rgba(0,0,0,.6); }
    </style><p>${text}</p>`;
  }
  return `<style>${BASE_CSS}
    body { display: flex; align-items: flex-end; justify-content: center; padding-bottom: ${tall ? 170 : 90}px; }
    p { font-size: ${tall ? 64 : 64}px; font-weight: 700; letter-spacing: -0.015em; text-align: center; line-height: 1.1;
      max-width: ${tall ? 940 : 1600}px; padding: 26px 46px; border-radius: 28px;
      background: rgba(14, 17, 22, 0.86); border: 2px solid rgba(74, 168, 255, 0.35);
      box-shadow: 0 20px 60px rgba(0,0,0,.55); backdrop-filter: blur(8px); }
  </style><p>${text}</p>`;
}

function slate(i, fmt) {
  return `<style>${BASE_CSS}
    body { background: repeating-linear-gradient(45deg, #1b2029 0 40px, #171b23 40px 80px);
      display: flex; flex-direction: column; align-items: center; justify-content: flex-start; gap: 14px; padding-top: 80px; }
    .k { font-size: 30px; letter-spacing: .3em; text-transform: uppercase; color: #8b98a8; }
    .n { font-size: ${fmt === 'tall' ? 48 : 56}px; color: #5b6878; font-weight: 600; text-align: center; padding: 0 60px; }
  </style><div class="k">AI shot ${i + 1} · anex.sh</div><div class="n">${SLATES[i]}</div>`;
}

function endCard(fmt) {
  const tall = fmt === 'tall';
  return `<style>${BASE_CSS}
    body { background: radial-gradient(ellipse at 50% 42%, #1b2433 0%, #0e1116 62%);
      display: flex; flex-direction: column; align-items: center; justify-content: center; }
    .logo { width: ${tall ? 300 : 260}px; height: ${tall ? 300 : 260}px; filter: drop-shadow(0 18px 50px rgba(74,168,255,.35)); }
    .logo svg { width: 100%; height: 100%; }
    h1 { margin-top: 34px; font-size: ${tall ? 150 : 150}px; font-weight: 800; letter-spacing: -0.03em; line-height: 1; }
    h1 span { background: linear-gradient(135deg, #4aa8ff, #b36bff); -webkit-background-clip: text; background-clip: text; color: transparent; }
    .tag { margin-top: 26px; font-size: ${tall ? 50 : 50}px; color: #c9d4df; font-weight: 500; text-align: center; padding: 0 40px; }
    .url { margin-top: ${tall ? 70 : 54}px; font-size: ${tall ? 64 : 60}px; font-weight: 700; padding: 18px 48px; border-radius: 999px;
      border: 3px solid transparent;
      background: linear-gradient(#0e1116, #0e1116) padding-box, linear-gradient(135deg, #4aa8ff, #b36bff) border-box; }
    .ai { position: absolute; bottom: ${tall ? 90 : 36}px; font-size: 22px; color: #6b7787; letter-spacing: .02em; }
  </style>
  <div class="logo">${logo}</div>
  <h1>Lu<span>Netka</span></h1>
  <div class="tag">Free &amp; open source${tall ? '<br>' : ' · '}self-hosted network map</div>
  <div class="url">lunetka.com</div>
  <div class="ai">Contains AI-generated footage</div>`;
}

// ------------------------------------------------------------------ Chrome
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const work = mkdtempSync(join(tmpdir(), 'lunetka-ov-'));
const port = 9300 + Math.floor(Math.random() * 500);
const chrome = spawn(CHROME, ['--headless=new', `--remote-debugging-port=${port}`, `--user-data-dir=${join(work, 'p')}`,
  '--no-first-run', '--hide-scrollbars', '--force-color-profile=srgb', 'about:blank'], { stdio: 'ignore' });
let wsUrl;
for (let i = 0; i < 50 && !wsUrl; i++) {
  try { wsUrl = (await (await fetch(`http://127.0.0.1:${port}/json/list`)).json()).find((t) => t.type === 'page')?.webSocketDebuggerUrl; } catch { /* */ }
  if (!wsUrl) await sleep(200);
}
const ws = new WebSocket(wsUrl);
await new Promise((r) => (ws.onopen = r));
let seq = 0;
const pending = new Map();
ws.onmessage = (m) => { const d = JSON.parse(m.data); if (d.id && pending.has(d.id)) { pending.get(d.id)(d); pending.delete(d.id); } };
const send = (method, params = {}) => new Promise((res) => { const id = ++seq; pending.set(id, res); ws.send(JSON.stringify({ id, method, params })); });

await send('Page.enable');
await send('Emulation.setDefaultBackgroundColorOverride', { color: { r: 0, g: 0, b: 0, a: 0 } });
try {
  for (const [fmt, { w, h }] of Object.entries(FORMATS)) {
    await send('Emulation.setDeviceMetricsOverride', { width: w, height: h, deviceScaleFactor: 1, mobile: false });
    const dir = join(out, fmt);
    mkdirSync(dir, { recursive: true });
    const pages = [
      ...CAPTIONS.map((c, i) => [`cap-${i + 1}`, caption(c, fmt)]),
      ...SLATES.map((_, i) => [`slate-${i + 1}`, slate(i, fmt)]),
      ['end', endCard(fmt)],
    ];
    for (const [name, body] of pages) {
      const file = join(work, `${name}.html`);
      writeFileSync(file, `<!doctype html><meta charset="utf-8">${body}`);
      await send('Page.navigate', { url: `file://${file}` });
      await sleep(400);
      const r = await send('Page.captureScreenshot', { format: 'png' });
      writeFileSync(join(dir, `${name}.png`), Buffer.from(r.result.data, 'base64'));
    }
    console.log(`${fmt}: ${pages.length} images`);
  }
} finally {
  ws.close();
  chrome.kill();
  await sleep(300);
  rmSync(work, { recursive: true, force: true });
}
