// Screenshots for lunetka.com, in every language, through headless Chrome.
//
//   node tools/website/shots.mjs --demo http://127.0.0.1:8491 --wizard http://127.0.0.1:8492 \
//        --detail "True NAS" [--langs en,cs] [--only flow,detail] [--out website/img]
//
// --demo: a demo server (tools/website/demo_server.py CONFIG); --wizard: the same
// script with --wizard (an empty DATA_DIR, so the setup wizard shows). No
// dependencies: Chrome is driven over the DevTools protocol with Node's built-in
// WebSocket, and ImageMagick (`magick`) writes the WebP files. Chrome runs with a
// throwaway profile in a temporary folder.
//
// Each image is a 1440×900 page at 2× scale, cropped and scaled down:
//   flow.webp, flow-static.webp  the map at 100 % (the first site), 40 frames
//   wizard.webp                  the wizard's "How do you want to start?" step
//   detail.webp                  the device drawer (--detail: the device's name)
//   review.webp, summary.webp    the left panels
//   bell.webp, log.webp          the change log as a panel and as a page
import { spawn, execFileSync } from 'node:child_process';
import { mkdtempSync, mkdirSync, rmSync, writeFileSync, readdirSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';

const LANGS = ['en', 'cs', 'de', 'es', 'fi', 'fr', 'hu', 'it', 'ja', 'nb', 'pl', 'zh', 'zh-TW', 'ko', 'nl', 'pt'];
const SHOTS = ['flow', 'wizard', 'detail', 'review', 'summary', 'bell', 'log'];
const CHROME = process.env.CHROME || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
const W = 1440, H = 900, DPR = 2;
const PANEL = { w: 880, h: 650 };          // a panel crop in CSS px → 1100×813
const PANEL_OUT = '1100x813';
const FRAMES = 40, FRAME_MS = 80;           // the flow animation: 40 frames, 80 ms each (3.2 s)

const args = Object.fromEntries(process.argv.slice(2).reduce((acc, a, i, all) => {
  if (a.startsWith('--')) acc.push([a.slice(2), all[i + 1]?.startsWith('--') ? true : all[i + 1] ?? true]);
  return acc;
}, []));
const out = resolve(args.out || 'website/img');
const langs = args.langs ? String(args.langs).split(',') : LANGS;
const only = args.only ? String(args.only).split(',') : SHOTS;
if (!args.demo || !args.detail) {
  console.error('usage: node tools/website/shots.mjs --demo URL --wizard URL --detail "device name" [--langs en,cs] [--only flow]');
  process.exit(2);
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const work = mkdtempSync(join(tmpdir(), 'lunetka-shots-'));

// ------------------------------------------------------------------ Chrome over CDP
const port = 9300 + Math.floor(Math.random() * 500);
const chrome = spawn(CHROME, [
  '--headless=new', `--remote-debugging-port=${port}`, `--user-data-dir=${join(work, 'profile')}`,
  '--no-first-run', '--no-default-browser-check', '--disable-extensions', '--hide-scrollbars',
  '--force-color-profile=srgb', '--font-render-hinting=none', `--window-size=${W},${H}`, 'about:blank',
], { stdio: 'ignore' });

async function connect() {
  for (let i = 0; i < 50; i++) {
    try {
      const list = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
      const page = list.find((t) => t.type === 'page');
      if (page) return page.webSocketDebuggerUrl;
    } catch { /* not up yet */ }
    await sleep(200);
  }
  throw new Error('Chrome did not start');
}

const ws = new WebSocket(await connect());
await new Promise((r, j) => { ws.onopen = r; ws.onerror = j; });
let seq = 0;
const pending = new Map();
ws.onmessage = (m) => {
  const msg = JSON.parse(m.data);
  if (msg.id && pending.has(msg.id)) {
    const { res, rej } = pending.get(msg.id);
    pending.delete(msg.id);
    msg.error ? rej(new Error(msg.error.message)) : res(msg.result);
  }
};
const send = (method, params = {}) => new Promise((res, rej) => {
  const id = ++seq;
  pending.set(id, { res, rej });
  ws.send(JSON.stringify({ id, method, params }));
  setTimeout(() => pending.has(id) && (pending.delete(id), rej(new Error(`${method} timed out`))), 30000);
});

async function js(expr) {
  const r = await send('Runtime.evaluate', { expression: `(async () => { ${expr} })()`, awaitPromise: true, returnByValue: true });
  if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description || r.exceptionDetails.text);
  return r.result.value;
}

async function until(cond, what, ms = 10000) {
  const t0 = Date.now();
  while (Date.now() - t0 < ms) {
    try { if (await js(`return !!(${cond})`)) return; } catch { /* the page is still navigating */ }
    await sleep(150);
  }
  throw new Error(`timed out waiting for ${what}`);
}

// What the screenshots leave out: the demo banner and the demo's notes in the weekly
// summary (the screenshots show a network, not "the demo"), the blinking caret.
const STYLE = `.demobar { display: none !important; } * { caret-color: transparent !important; }`;

await send('Page.enable');
await send('Runtime.enable');
await send('Emulation.setDeviceMetricsOverride', { width: W, height: H, deviceScaleFactor: DPR, mobile: false });
await send('Page.addScriptToEvaluateOnNewDocument', {
  source: `addEventListener('DOMContentLoaded', () => { const s = document.createElement('style'); s.textContent = ${JSON.stringify(STYLE)}; document.head.append(s); });`,
});

/** A fresh page in `lang`: the origin's storage cleared (the change log is all unread, the map
 *  at its default zoom), the language saved before the app starts. */
let langScript = null;
async function open(base, lang, hash = '') {
  await send('Page.navigate', { url: 'about:blank' });
  await sleep(200);
  await send('Storage.clearDataForOrigin', { origin: new URL(base).origin, storageTypes: 'local_storage,session_storage' });
  if (langScript) await send('Page.removeScriptToEvaluateOnNewDocument', { identifier: langScript });
  langScript = (await send('Page.addScriptToEvaluateOnNewDocument', {
    source: `if (location.protocol.startsWith('http')) localStorage.setItem('lunetka.lang', ${JSON.stringify(lang)});`,
  })).identifier;
  await send('Page.navigate', { url: `${base}/${hash}` });
  await until(`location.href.startsWith(${JSON.stringify(base)}) && document.readyState === 'complete'`, 'the page');
}

async function capture(clip) {
  const r = await send('Page.captureScreenshot', { format: 'png', clip: { ...clip, scale: 1 }, captureBeyondViewport: false });
  return Buffer.from(r.data, 'base64');
}

function webp(png, dest, size, quality = 80) {
  const tmp = join(work, 'shot.png');
  writeFileSync(tmp, png);
  execFileSync('magick', [tmp, '-resize', size, '-quality', String(quality), '-define', 'webp:method=6', dest]);
}

const nodeBy = (name) => `[...document.querySelectorAll('button.node')].find((b) => b.textContent.includes(${JSON.stringify(name)}))`;
const headerButton = (i) => `document.querySelectorAll('header button.hbtn')[${i}]`;
const mapReady = `document.querySelectorAll('button.node').length > 3 && document.querySelector('button.pct')`;

// ------------------------------------------------------------------ the shots
async function shotFlow(lang, dir) {
  await open(args.demo, lang);
  await until(mapReady, 'the map');
  await js(`document.querySelector('button.pct').click();`);   // 100 %
  await sleep(600);
  // drag the map so the first site is in the middle of the window, then crop to it
  const rect = `const r = document.querySelector('section.tree').getBoundingClientRect();
    return { x: r.x, y: r.y, w: r.width, h: r.height };`;
  const site = await js(rect);
  const to = { x: (W - site.w) / 2, y: 140 };
  const from = { x: 40, y: H - 40 };        // a corner of the map with no card (the zoom buttons are bottom right)
  const at = (k) => ({ x: from.x + ((to.x - site.x) * k) / 10, y: from.y + ((to.y - site.y) * k) / 10 });
  const mouse = (type, p, buttons = 1) => send('Input.dispatchMouseEvent', { type, x: p.x, y: p.y, button: 'left', buttons, clickCount: 1 });
  await mouse('mousePressed', from);
  for (let k = 1; k <= 10; k++) await mouse('mouseMoved', at(k));
  await mouse('mouseReleased', at(10), 0);
  await mouse('mouseMoved', { x: 5, y: H - 5 }, 0);   // no hover highlight
  await sleep(500);
  const now = await js(rect);
  const pad = 14;
  const x = Math.max(0, Math.round(now.x - pad)), y = Math.max(0, Math.round(now.y - pad));
  const crop = { x, y, width: Math.min(W - x, Math.round(now.w + 2 * pad)), height: Math.min(H - y, Math.round(now.h + 2 * pad)) };
  const frames = join(work, `flow-${lang}`);
  rmSync(frames, { recursive: true, force: true });
  mkdirSync(frames);
  await js(`document.getAnimations().forEach((a) => a.pause());`);
  for (let i = 0; i < FRAMES; i++) {
    await js(`document.getAnimations().forEach((a) => { a.pause(); a.currentTime = ${i * FRAME_MS}; });`);
    await sleep(40);
    writeFileSync(join(frames, `f-${String(i).padStart(2, '0')}.png`), await capture(crop));
  }
  const size = `${crop.width}x${crop.height}`;
  const list = readdirSync(frames).sort().map((f) => join(frames, f));
  execFileSync('magick', [list[0], '-resize', size, '-quality', '80', join(dir, 'flow-static.webp')]);
  execFileSync('magick', ['-delay', String(FRAME_MS / 10), '-loop', '0', ...list, '-resize', size,
    '-quality', '62', '-define', 'webp:method=6', join(dir, 'flow.webp')]);
}

// The wizard server starts with an empty DATA_DIR. The first wizard shot sets a throwaway
// admin password there (generated here, never stored) and logs in, so the wizard skips its
// password step, as it does for someone who set the password before.
let wizardPassword = null;
const post = (path, body) => `return (await fetch(${JSON.stringify(path)}, { method: 'POST',
  headers: { 'X-LuNetka': '1', 'Content-Type': 'application/json' }, body: JSON.stringify(${JSON.stringify(body)}) })).status`;

async function shotWizard(lang, dir) {
  if (!args.wizard) return console.warn('  (no --wizard server: wizard skipped)');
  await open(args.wizard, lang);
  if (!wizardPassword) {
    wizardPassword = Math.random().toString(36).slice(2) + Math.random().toString(36).slice(2);
    const st = await js(post('api/setup/password', { password: wizardPassword }));
    if (st >= 300) throw new Error(`the wizard server already has a password (${st}): start it on a fresh, empty --data folder`);
  }
  if ((await js(post('api/login', { password: wizardPassword }))) >= 300) throw new Error('login to the wizard server failed');
  await open(args.wizard, lang);
  await until(`document.querySelector('.progress')`, 'the wizard');
  await js(`[...document.querySelectorAll('.actions .btn')].at(-1).click();`);
  await until(`document.querySelector('.mode')`, 'the start step');
  await sleep(300);
  const box = await js(`const r = document.querySelector('main').getBoundingClientRect(); return { x: r.x, y: r.y, w: r.width, h: r.height };`);
  const pad = 26;
  const clip = { x: box.x - pad, y: box.y - pad, width: box.w + 2 * pad, height: box.h + 2 * pad };
  webp(await capture(clip), join(dir, 'wizard.webp'), `${Math.round(clip.width * 1.25)}x`);
}

async function shotDetail(lang, dir) {
  await open(args.demo, lang);
  await until(mapReady, 'the map');
  await js(`${nodeBy(args.detail)}.click();`);
  await until(`document.querySelector('.drawer.open')`, 'the drawer');
  await sleep(1500);   // the history chart
  webp(await capture({ x: W - PANEL.w, y: 0, width: PANEL.w, height: PANEL.h }), join(dir, 'detail.webp'), PANEL_OUT);
}

async function shotLeft(lang, dir, i, name) {
  await open(args.demo, lang);
  await until(mapReady, 'the map');
  await js(`${headerButton(i)}.click();`);
  await sleep(2500);
  if (name === 'summary') {   // the demo's notes ("example text, no AI call")
    await js(`const p = document.querySelector('p.lead'); if (p) p.style.display = 'none';
      document.querySelectorAll('section.ai > p.note').forEach((n) => (n.style.display = 'none'));`);
    await sleep(200);
  }
  webp(await capture({ x: 0, y: 0, width: PANEL.w, height: PANEL.h }), join(dir, `${name}.webp`), PANEL_OUT);
}

async function shotBell(lang, dir) {
  await open(args.demo, lang);
  await until(mapReady, 'the map');
  await js(`document.querySelector('header button.bell').click();`);
  await sleep(2000);
  webp(await capture({ x: W - PANEL.w, y: 0, width: PANEL.w, height: PANEL.h }), join(dir, 'bell.webp'), PANEL_OUT);
}

async function shotLog(lang, dir) {
  // the page at a narrower window, so the crop shows both of its edges
  await send('Emulation.setDeviceMetricsOverride', { width: PANEL.w, height: PANEL.h, deviceScaleFactor: DPR, mobile: false });
  try {
    await open(args.demo, lang, '#/log');
    await sleep(2500);
    webp(await capture({ x: 0, y: 0, width: PANEL.w, height: PANEL.h }), join(dir, 'log.webp'), PANEL_OUT);
  } finally {
    await send('Emulation.setDeviceMetricsOverride', { width: W, height: H, deviceScaleFactor: DPR, mobile: false });
  }
}

const RUN = {
  flow: shotFlow, wizard: shotWizard, detail: shotDetail,
  review: (l, d) => shotLeft(l, d, 0, 'review'), summary: (l, d) => shotLeft(l, d, 1, 'summary'),
  bell: shotBell, log: shotLog,
};

let failed = false;
try {
  for (const lang of langs) {
    const dir = join(out, lang);
    mkdirSync(dir, { recursive: true });
    for (const name of only) {
      process.stdout.write(`${lang} ${name}… `);
      try {
        await RUN[name](lang, dir);
        console.log('ok');
      } catch (e) {
        failed = true;
        console.log(`FAILED: ${e.message}`);
      }
    }
  }
} finally {
  ws.close();
  chrome.kill();
  await sleep(300);
  rmSync(work, { recursive: true, force: true });
}
process.exit(failed ? 1 : 0);
