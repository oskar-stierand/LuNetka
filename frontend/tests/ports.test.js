import { test } from 'node:test';
import assert from 'node:assert/strict';
import { appName, certWarning, monitorFor, portLines, portUrl, progress } from '../src/lib/ports.js';

const web = { port: 8123, service: 'http', http: { scheme: 'http', status: 200, title: 'Home Assistant' }, app: 'home_assistant' };
const tlsUi = { port: 443, http: { scheme: 'https', status: 200 }, tls: { self_signed: true, days_left: 300 } };

test('portUrl', () => {
  assert.equal(portUrl('192.168.1.5', web), 'http://192.168.1.5:8123/');
  assert.equal(portUrl('nas.local', tlsUi), 'https://nas.local/');
  assert.equal(portUrl('fd7a::1', { port: 80, http: { scheme: 'http' } }), 'http://[fd7a::1]/');
  assert.equal(portUrl('192.168.1.5', { port: 22, banner: 'SSH-2.0' }), null);
  assert.equal(portUrl('', web), null);
  assert.equal(portUrl('10.0.0.2', { port: 5357, http: { scheme: 'http', status: 501 } }), null);
  assert.equal(portUrl('192.168.0.1', { port: 1900, http: { scheme: 'http', status: 404 } }), null);
});

test('monitorFor: http for web UIs, TCP port otherwise', () => {
  assert.deepEqual(monitorFor('10.0.0.2', web),
    { type: 'http', url: 'http://10.0.0.2:8123/', timeout: 5, max_status: 400, verify_tls: true });
  assert.equal(monitorFor('10.0.0.2', tlsUi).verify_tls, false); // self-signed
  const login = { port: 80, http: { scheme: 'http', status: 401, realm: 'Router' } };
  assert.equal(monitorFor('10.0.0.1', login).max_status, 500); // a login page means "up"
  assert.deepEqual(monitorFor('10.0.0.2', { port: 22, service: 'ssh' }), { type: 'ping', target: '', port: 22, timeout: 2 });
  assert.equal(monitorFor('10.0.0.2', { port: 5357, http: { scheme: 'http', status: 501 } }).type, 'ping');
});

test('portLines and appName', () => {
  assert.deepEqual(portLines(web), ['Home Assistant']);
  assert.deepEqual(portLines({ banner: 'SSH-2.0-OpenSSH_9.6' }), ['SSH-2.0-OpenSSH_9.6']);
  assert.deepEqual(portLines({ http: { status: 302, location: '/ui/', server: 'nginx' } }), ['nginx', 'HTTP 302 → /ui/']);
  assert.equal(appName('truenas'), 'TrueNAS');
  assert.equal(appName('tplink'), 'TP-Link');
  assert.equal(appName('something_new'), 'something_new');
  assert.equal(appName(undefined), '');
});

test('certWarning and progress', () => {
  assert.equal(certWarning({ days_left: -2 }), 'expired');
  assert.equal(certWarning({ days_left: 10 }), 'soon');
  assert.equal(certWarning({ days_left: 200 }), null);
  assert.equal(certWarning(null), null);
  assert.equal(progress({ state: 'running', phase: 'scan', done: 50, total: 100 }), 45);
  assert.equal(progress({ state: 'running', phase: 'identify', done: 1, total: 2 }), 95);
  assert.equal(progress({ state: 'done' }), 0);
});
