import { test } from 'node:test';
import assert from 'node:assert/strict';
import { DEMO_KEY, aiPanel, demoFeatures, demoPath, leaveRoute, readDemo, writeDemo } from '../src/lib/demo.js';

function memory() {
  const m = new Map();
  return { getItem: (k) => (m.has(k) ? m.get(k) : null), setItem: (k, v) => m.set(k, String(v)), removeItem: (k) => m.delete(k), m };
}

test('demoPath sends map requests to the demo endpoints only when on', () => {
  assert.equal(demoPath('/api/config', false), '/api/config');
  assert.equal(demoPath('/api/config', true), '/api/demo/config');
  assert.equal(demoPath('/api/status', true), '/api/demo/status');
  assert.equal(demoPath('/api/history/nas?range=7d', true), '/api/demo/history/nas?range=7d');
  assert.equal(demoPath('/api/admin/review', true), '/api/demo/review');
  assert.equal(demoPath('/api/admin/changes?limit=5&after=3', true), '/api/demo/changes?limit=5&after=3');
  assert.equal(demoPath('/api/admin/changes?limit=5', false), '/api/admin/changes?limit=5');
  assert.equal(demoPath('/api/admin/outages/nas', true), '/api/demo/outages/nas');
  assert.equal(demoPath('/api/admin/summaries?language=cs', true), '/api/demo/summaries?language=cs');
  // everything else is left alone (and the server refuses it in a demo anyway)
  assert.equal(demoPath('/api/auth', true), '/api/auth');
  assert.equal(demoPath('/api/admin/config', true), '/api/admin/config');
  assert.equal(demoPath('/api/configx', true), '/api/configx');
});

test('readDemo / writeDemo keep the origin in storage', () => {
  const s = memory();
  assert.equal(readDemo(s), null);
  writeDemo(s, 'wizard');
  assert.equal(s.m.get(DEMO_KEY), 'wizard');
  assert.equal(readDemo(s), 'wizard');
  writeDemo(s, 'settings');
  assert.equal(readDemo(s), 'settings');
  writeDemo(s, null);
  assert.equal(readDemo(s), null);
  writeDemo(s, 'nonsense');
  assert.equal(readDemo(s), null);
  s.setItem(DEMO_KEY, 'evil');
  assert.equal(readDemo(s), null);
});

test('readDemo / writeDemo survive a storage that throws', () => {
  const bad = { getItem() { throw new Error('denied'); }, setItem() { throw new Error('denied'); }, removeItem() { throw new Error('denied'); } };
  assert.equal(readDemo(bad), null);
  writeDemo(bad, 'wizard');
  assert.equal(readDemo(undefined), null);
});

test('leaveRoute goes back to Settings or the start', () => {
  assert.equal(leaveRoute('settings'), '#/settings');
  assert.equal(leaveRoute('wizard'), '#/');
  assert.equal(leaveRoute('map'), '#/');
  assert.equal(leaveRoute(null), '#/');
});

test('demoFeatures: nothing that changes or measures in a demo', () => {
  const admin = { logged_in: true, assistant: true };
  assert.deepEqual(demoFeatures({ auth: admin }),
    { on: false, admin: true, review: true, log: true, ai: true, speedtest: true, settings: true, leave: false });
  assert.deepEqual(demoFeatures({ auth: { logged_in: false, assistant: true } }),
    { on: false, admin: false, review: false, log: false, ai: false, speedtest: true, settings: true, leave: false });
  // the in-app demo: review yes, AI no (it would run on the real server), leave yes
  assert.deepEqual(demoFeatures({ local: true, auth: admin }),
    { on: true, admin: false, review: true, log: true, ai: false, speedtest: false, settings: false, leave: true });
  // a LUNETKA_DEMO server: the AI only when a key is set, nothing to leave
  assert.deepEqual(demoFeatures({ server: true, auth: { logged_in: false, assistant: true, demo: true } }),
    { on: true, admin: false, review: true, log: true, ai: true, speedtest: false, settings: false, leave: false });
  assert.equal(demoFeatures({ server: true, auth: { assistant: false } }).ai, false);
});

test('aiPanel: the AI button shows a setup notice when the assistant is off', () => {
  const off = { assistant: false, logged_in: true };
  assert.equal(aiPanel(demoFeatures({ auth: { assistant: true, logged_in: true } }), {}), 'chat');
  assert.equal(aiPanel(demoFeatures({ auth: off }), off), 'setup');
  assert.equal(aiPanel(demoFeatures({ auth: { assistant: false } }), { assistant: false }), 'setup');
  assert.equal(aiPanel(demoFeatures({ auth: { assistant: true } }), { assistant: true }), 'login');
  // a demo without the assistant has no Settings to point to: hidden
  assert.equal(aiPanel(demoFeatures({ local: true, auth: off }), off), null);
  assert.equal(aiPanel(demoFeatures({ server: true, auth: { assistant: true } }), {}), 'chat');
});
