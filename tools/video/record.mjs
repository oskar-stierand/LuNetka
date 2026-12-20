// Screen recordings of LuNetka for the promo video, through headless Chrome.
//
//   node tools/video/record.mjs --url http://127.0.0.1:8495 --data DATA --out OUT \
//        [--format wide|tall] [--only map,outage,ai] [--still]
//
// --url and --data: a server from tools/video/record_server.py and its DATA_DIR (the
// outage is started by touching DATA/nas-down). Each scene is a loop of screenshots
// JPEG frames with timestamps in OUT/<format>/<scene>/, plus frames.txt for ffmpeg's
// concat demuxer (each frame held until the next) and marks.json (seconds from the
// start: when the NAS turned red, when the bell opened…), so the edit can cut to
// the moments. --still writes one screenshot of the map per format, to check the layout.
//
// No dependencies: Chrome over the DevTools protocol with Node's built-in WebSocket.
import { spawn } from 'node:child_process';
import { mkdtempSync, mkdirSync, rmSync, writeFileSync, closeSync, openSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';

const CHROME = process.env.CHROME || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
// CSS viewport × scale = the video frame
const FORMATS = {
  wide: { w: 1280, h: 720, dpr: 1.5 },   // 1920×1080: the whole map
  tall: { w: 432, h: 768, dpr: 2.5 },    // 1080×1920
};
// closer views for the scenes about one thing (the outage, the chat): bigger text
const CLOSE = { wide: { w: 960, h: 540, dpr: 2 } };
const SCENES = ['map', 'outage', 'ai'];
const QUESTION = 'What went down today?';

const args = Object.fromEntries(process.argv.slice(2).reduce((acc, a, i, all) => {
  if (a.startsWith('--')) acc.push([a.slice(2), all[i + 1]?.startsWith('--') ? true : all[i + 1] ?? true]);
  return acc;
}, []));
if (!args.url || !args.data || !args.out) {
  console.error('usage: node tools/video/record.mjs --url URL --data DATA --out OUT [--format wide|tall] [--only map,outage,ai] [--still]');
  process.exit(2);
}
const base = String(args.url).replace(/\/$/, '');
const flag = join(resolve(args.data), 'nas-down');
const out = resolve(args.out);
const formats = args.format ? String(args.format).split(',') : Object.keys(FORMATS);
const only = args.only ? String(args.only).split(',') : SCENES;

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const work = mkdtempSync(join(tmpdir(), 'lunetka-rec-'));

const port = 9300 + Math.floor(Math.random() * 500);
const chrome = spawn(CHROME, [
  '--headless=new', `--remote-debugging-port=${port}`, `--user-data-dir=${join(work, 'profile')}`,
  '--no-first-run', '--no-default-browser-check', '--disable-extensions', '--hide-scrollbars',
  '--force-color-profile=srgb', '--font-render-hinting=none', '--window-size=1920,1920', 'about:blank',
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
const listeners = new Map();
ws.onmessage = (m) => {
  const msg = JSON.parse(m.data);
  if (msg.id && pending.has(msg.id)) {
    const { res, rej } = pending.get(msg.id);
    pending.delete(msg.id);
    msg.error ? rej(new Error(msg.error.message)) : res(msg.result);
  } else if (msg.method && listeners.has(msg.method)) {
    listeners.get(msg.method)(msg.params);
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

async function until(cond, what, ms = 20000) {
  const t0 = Date.now();
  while (Date.now() - t0 < ms) {
    try { if (await js(`return !!(${cond})`)) return; } catch { /* navigating */ }
    await sleep(100);
  }
  throw new Error(`timed out waiting for ${what}`);
}

// the video shows a network, not "the demo": no demo banner, no caret blink
const STYLE = `.demobar { display: none !important; } * { caret-color: transparent !important; user-select: none !important; }
  @media (max-width: 600px) { .legend { display: none !important; } }`;
await send('Page.enable');
await send('Runtime.enable');
await send('Page.addScriptToEvaluateOnNewDocument', {
  source: `if (location.protocol.startsWith('http')) localStorage.setItem('lunetka.lang', 'en');
    addEventListener('DOMContentLoaded', () => { const s = document.createElement('style'); s.textContent = ${JSON.stringify(STYLE)}; document.head.append(s); });`,
});

async function open(hash = '') {
  await send('Page.navigate', { url: 'about:blank' });
  await sleep(200);
  await send('Storage.clearDataForOrigin', { origin: new URL(base).origin, storageTypes: 'local_storage,session_storage' });
  await send('Page.navigate', { url: `${base}/${hash}` });
}
const mapReady = `document.querySelectorAll('button.node').length > 3 && !document.querySelector('button.node .live:empty')`;
const nodeBy = (name) => `[...document.querySelectorAll('button.node')].find((b) => b.querySelector('.nm')?.textContent.trim() === ${JSON.stringify(name)})`;

/** The map at 100 % with the card `name` at (fx, fy) of the viewport, dragged there in
 *  `steps` mouse moves `ms` apart (a visible pan when recording). */
async function centerOn(name, fx, fy, steps = 1, ms = 0) {
  await js(`const b = document.querySelector('button.pct'); if (b && !b.textContent.includes('100')) b.click();`);
  await sleep(500);
  const v = await js(`return { w: innerWidth, h: innerHeight };`);
  const card = await js(`const r = ${nodeBy(name)}.getBoundingClientRect(); return { x: r.x + r.width / 2, y: r.y + r.height / 2 };`);
  // a starting point on the map's background, not on a card or a button
  const from = await js(`for (const [x, y] of [[0.5, 0.97], [0.97, 0.6], [0.2, 0.97], [0.5, 0.55], [0.97, 0.35], [0.2, 0.5]]) {
      const el = document.elementFromPoint(innerWidth * x, innerHeight * y);
      if (el && el.closest('.map, .tree, section') && !el.closest('button, a, .zoom, header, .legend')) return { x: innerWidth * x, y: innerHeight * y };
    } return null;`);
  if (!from) throw new Error('no empty spot to drag the map from');
  const dx = v.w * fx - card.x, dy = v.h * fy - card.y;
  const mouse = (type, p, buttons = 1) => send('Input.dispatchMouseEvent', { type, x: p.x, y: p.y, button: 'left', buttons, clickCount: 1 });
  const ease = (k) => 0.5 - Math.cos(Math.PI * k) / 2;
  await mouse('mousePressed', from);
  for (let k = 1; k <= Math.max(steps, 6); k++) {
    const e = ease(k / Math.max(steps, 6));
    await mouse('mouseMoved', { x: from.x + dx * e, y: from.y + dy * e });
    if (ms) await sleep(ms);
  }
  await mouse('mouseReleased', { x: from.x + dx, y: from.y + dy }, 0);
  await mouse('mouseMoved', { x: v.w - 3, y: 3 }, 0);   // parked top right: the left edge opens the AI chat
}

// ------------------------------------------------------------------ the screencast
let rec = null;
async function start(dir, fmt) {
  rmSync(dir, { recursive: true, force: true });
  mkdirSync(dir, { recursive: true });
  rec = { dir, frames: [], t0: null, wall0: Date.now(), marks: {}, on: true };
  // Page.captureScreenshot in a loop, not the screencast: the screencast sends frames at
  // CSS size, the screenshot at the device scale (1920×1080, 1080×1920)
  rec.loop = (async () => {
    const r = rec;
    while (r.on) {
      const t = Date.now();
      let shot;
      try {   // a capture during a navigation can fail or hang: skip that frame
        shot = await Promise.race([send('Page.captureScreenshot', { format: 'jpeg', quality: 90, optimizeForSpeed: true }),
          sleep(2000).then(() => null)]);
      } catch { shot = null; }
      if (!shot) { await sleep(50); continue; }
      if (r.t0 === null) r.t0 = t;
      const file = `f-${String(r.frames.length).padStart(5, '0')}.jpg`;
      writeFileSync(join(r.dir, file), Buffer.from(shot.data, 'base64'));
      r.frames.push({ file, t: (t - r.t0) / 1000 });
    }
  })();
}
const mark = (name) => { rec.marks[name] = (Date.now() - rec.wall0) / 1000; };

async function stop() {
  await sleep(300);
  const r = rec;
  r.on = false;
  await r.loop;
  rec = null;
  // the concat list: each frame until the next one, the last for 0.5 s
  const lines = ['ffconcat version 1.0'];
  r.frames.forEach((fr, i) => {
    const next = r.frames[i + 1];
    lines.push(`file '${fr.file}'`, `duration ${(next ? next.t - fr.t : 0.5).toFixed(4)}`);
  });
  if (r.frames.length) lines.push(`file '${r.frames.at(-1).file}'`);
  writeFileSync(join(r.dir, 'frames.txt'), lines.join('\n') + '\n');
  writeFileSync(join(r.dir, 'marks.json'), JSON.stringify({ ...r.marks, length: r.frames.at(-1)?.t ?? 0 }, null, 2));
  return r.frames.length;
}

// ------------------------------------------------------------------ the scenes
async function typeSlowly(text) {
  for (const ch of text) {
    await send('Input.insertText', { text: ch });
    await sleep(55);
  }
}

const SCENE = {
  // the whole map, live (the links' flow animation); on a phone a slow pan down it
  async map(dir, fmt) {
    rmSync(flag, { force: true });
    await open();
    await until(mapReady, 'the map');
    await sleep(1500);
    await start(dir, fmt);
    await sleep(1500);
    if (fmt === 'tall') {
      mark('pan');
      await centerOn('Gaming PC', 0.5, 0.35, 60, 30);
    }
    await sleep(fmt === 'tall' ? 1500 : 3000);
  },
  // the NAS goes down: red on the map, the bell, the device's drawer
  async outage(dir, fmt) {
    rmSync(flag, { force: true });
    await open();
    await until(mapReady, 'the map');
    await centerOn('NAS', 0.5, fmt === 'tall' ? 0.3 : 0.45);
    await sleep(800);
    await start(dir, fmt);
    await sleep(1000);
    closeSync(openSync(flag, 'w'));   // touch
    mark('flag');
    await until(`${nodeBy('NAS')}?.classList.contains('off')`, 'the NAS turning red', 40000);
    mark('red');
    await sleep(1800);
    await js(`document.querySelector('header button.bell').click();`);
    mark('bell');
    await sleep(2600);
    await js(`${nodeBy('NAS')}.click();`);
    await until(`document.querySelector('.drawer.open')`, 'the drawer');
    mark('drawer');
    await sleep(3500);
  },
  // the assistant: the question typed, the answer streamed
  async ai(dir, fmt) {
    closeSync(openSync(flag, 'w'));
    await open();
    await until(mapReady, 'the map');
    await until(`${nodeBy('NAS')}?.classList.contains('off')`, 'the NAS red', 40000);
    await sleep(500);
    await start(dir, fmt);
    await sleep(700);
    await js(`[...document.querySelectorAll('header button.hbtn')].find((b) => b.textContent.includes('✦')).click();`);
    mark('panel');
    await until(`document.querySelector('form.ask textarea')`, 'the assistant panel');
    await sleep(900);
    await js(`document.querySelector('form.ask textarea').focus();`);
    mark('typing');
    await typeSlowly(QUESTION);
    await sleep(400);
    await js(`document.querySelector('form.ask').requestSubmit();`);
    mark('sent');
    await until(`document.body.innerText.includes('other devices are online.')`, 'the answer', 30000);
    mark('answered');
    await sleep(2500);
  },
};

let failed = false;
try {
  for (const fmt of formats) {
    const f = FORMATS[fmt];
    await send('Emulation.setDeviceMetricsOverride', { width: f.w, height: f.h, deviceScaleFactor: f.dpr, mobile: fmt === 'tall' });
    if (args.still) {
      rmSync(flag, { force: true });
      await open();
      await until(mapReady, 'the map');
      await sleep(1500);
      mkdirSync(out, { recursive: true });
      const r = await send('Page.captureScreenshot', { format: 'png' });
      writeFileSync(join(out, `still-${fmt}.png`), Buffer.from(r.data, 'base64'));
      console.log(`${fmt} still ok`);
      continue;
    }
    for (const name of only) {
      const v = name !== 'map' && CLOSE[fmt] ? CLOSE[fmt] : f;
      await send('Emulation.setDeviceMetricsOverride', { width: v.w, height: v.h, deviceScaleFactor: v.dpr, mobile: fmt === 'tall' });
      process.stdout.write(`${fmt} ${name}… `);
      try {
        await SCENE[name](join(out, fmt, name), fmt);
        console.log(`${await stop()} frames`);
      } catch (e) {
        failed = true;
        if (rec) await stop();
        console.log(`FAILED: ${e.message}`);
      }
    }
  }
} finally {
  rmSync(flag, { force: true });
  ws.close();
  chrome.kill();
  await sleep(300);
  rmSync(work, { recursive: true, force: true });
}
process.exit(failed ? 1 : 0);
