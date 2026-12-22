import { test } from 'node:test';
import assert from 'node:assert/strict';
import { cleanAlerts, downAfterSeconds, monitoredNodes, secretsPayload, setChannel, setNodeAlert, withDefaults } from '../src/lib/alerts.js';

const nodes = [{ id: 'r', monitor: { type: 'ping' } }, { id: 'net' }, { id: 'pc', monitor: { type: 'ping' } }];

test('defaults and channels', () => {
  assert.deepEqual(withDefaults(undefined).channels, []);
  assert.equal(withDefaults({ failures: 5 }).failures, 5);
  assert.deepEqual(setChannel(['webhook'], 'ntfy', true), ['ntfy', 'webhook']);
  assert.deepEqual(setChannel(['ntfy', 'webhook'], 'ntfy', false), ['webhook']);
  assert.deepEqual(setChannel(['ntfy'], 'ntfy', true), ['ntfy']);
});

test('which devices alert', () => {
  assert.deepEqual(monitoredNodes(nodes).map((n) => n.id), ['r', 'pc']);
  assert.deepEqual(setNodeAlert([], nodes, 'pc', false), ['pc']);
  assert.deepEqual(setNodeAlert(['pc', 'gone'], nodes, 'pc', true), []);
});

test('cleanAlerts drops empty values and unknown devices', () => {
  assert.deepEqual(cleanAlerts({ channels: ['ntfy'], failures: '4', exclude: ['pc', 'gone'], language: '', ha_service: ' ' }, nodes),
    { channels: ['ntfy'], failures: 4, recovery: true, reboot: true, exclude: ['pc'], verify_tls: true, weekly_summary: false });
  assert.equal(cleanAlerts({ reboot: false }, nodes).reboot, false); // reboot alerts turned off
  // "also send the weekly summary" survives a save (it used to be dropped on every one)
  assert.equal(cleanAlerts({ weekly_summary: true }, nodes).weekly_summary, true);
  assert.equal(cleanAlerts({ ha_service: ' notify.x ', language: 'cs' }, nodes).ha_service, 'notify.x');
});

test('secretsPayload keeps empty fields and clears on request', () => {
  assert.deepEqual(secretsPayload({ ntfy: { url: ' https://ntfy.sh/t ', token: '' } }, ['telegram.bot_token']), {
    ntfy: { url: 'https://ntfy.sh/t', token: null },
    telegram: { bot_token: '', chat_id: null },
    webhook: { url: null },
  });
});

test('downAfterSeconds', () => {
  assert.equal(downAfterSeconds(3, 30), 90);
  assert.equal(downAfterSeconds('', 30), 0);
});
