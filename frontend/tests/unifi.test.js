import { test } from 'node:test';
import assert from 'node:assert/strict';
import { firmwareVersion, humanUptime, lastReboot, modelText } from '../src/lib/unifi.js';

test('firmwareVersion picks x.y.z out of the build string', () => {
  assert.equal(firmwareVersion('BZ.mt7621_6.7.57+15670.260722.0519'), '6.7.57');
  assert.equal(firmwareVersion('US.mt7621.v4.3.21.11325.210318.1109'), '4.3.21.11325');
  assert.equal(firmwareVersion('custom'), 'custom');
  assert.equal(firmwareVersion(undefined), '');
});

test('humanUptime: days, hours or minutes, in the locale', () => {
  assert.equal(humanUptime(2891313, 'en'), '33 days');
  assert.match(humanUptime(2891313, 'cs'), /^33 dn/); // ICU: "dnů" or "dní"
  assert.equal(humanUptime(30 * 3600, 'en'), '30 hours');
  assert.equal(humanUptime(3600, 'en'), '1 hour');
  assert.equal(humanUptime(125, 'en'), '2 minutes');
  assert.equal(humanUptime(-1), '');
  assert.equal(humanUptime('x'), '');
});

test('modelText', () => {
  assert.equal(modelText({ model: 'UAP-nanoHD', short_model: 'U7NHD' }), 'UAP-nanoHD (U7NHD)');
  assert.equal(modelText({ short_model: 'U7NHD' }), 'U7NHD');
  assert.equal(modelText(null), '');
});

test('lastReboot: boot time from uptime, previous run only for the same boot', () => {
  const now = 1_800_000_000;
  assert.deepEqual(lastReboot(1000, now), { at: now - 1000, previous_uptime: null });
  assert.deepEqual(lastReboot(1000, now, { at: now - 1010, previous_uptime: 5000 }), { at: now - 1000, previous_uptime: 5000 });
  // an older recorded reboot (the device has booted again since, e.g. after an outage)
  assert.deepEqual(lastReboot(1000, now, { at: now - 90000, previous_uptime: 5000 }), { at: now - 1000, previous_uptime: null });
  // no current uptime (device down): what the history knows
  assert.deepEqual(lastReboot(undefined, now, { at: 5, previous_uptime: 1 }), { at: 5, previous_uptime: 1 });
  assert.equal(lastReboot(undefined, now), null);
});

// ---- the UniFi check proposed for devices found through UniFi discovery
import { applyScanToSite, checkFor, lanNodes } from '../src/lib/discover.js';
import { cleanNode, newMonitor } from '../src/lib/editing.js';
import { buildConfig, newAnswers, newDevice } from '../src/lib/wizard.js';

const NANOHD = {
  ip: '192.168.50.11', name: 'Cabin AP nanoHD', type: 'ap', manufacturer: 'Ubiquiti', model: 'UAP-nanoHD',
  ports: [22], answers_ping: true,
  unifi: { model: 'UAP-nanoHD', short_model: 'U7NHD', firmware: 'BZ.mt7621_6.7.57+15670.260722.0519', uptime: 2891313 },
};

test('checkFor proposes the UniFi check for a device that answered UniFi discovery', () => {
  assert.deepEqual(checkFor(NANOHD), { type: 'unifi' });
  assert.deepEqual(checkFor({ ...NANOHD, unifi: null }), { type: 'ping' });
  assert.deepEqual(lanNodes([NANOHD], 'r', [])[0].monitor, { type: 'unifi' });
});

test('wizard: a scanned UniFi AP and device keep the UniFi check', () => {
  const answers = newAnswers({ siteName: 'Chata' });
  applyScanToSite(answers.sites[0], [{ ip: '192.168.50.1', name: 'Router', type: 'router', ports: [] }, NANOHD,
    { ...NANOHD, ip: '192.168.50.12', name: 'Second AP' }], '192.168.50.1', newDevice);
  const labels = { network: 'N', site: 'S', internet: 'I', router: 'R', switch: 'SW', ap: 'AP', tailscale: 'T',
    internetKind: { fiber: 'Fiber' } };
  const cfg = buildConfig(answers, labels);
  const byName = Object.fromEntries(cfg.nodes.map((n) => [n.name, n]));
  assert.deepEqual(byName['Cabin AP nanoHD'].monitor, { type: 'unifi' }); // took the AP slot
  assert.deepEqual(byName['Second AP'].monitor, { type: 'unifi' });       // a device row
  assert.deepEqual(byName.Router.monitor, { type: 'ping' });
});

test('device form: the UniFi check needs an address or a target', () => {
  assert.deepEqual(newMonitor('unifi'), { type: 'unifi', target: '', timeout: 2 });
  const base = { id: 'ap', name: 'AP', site: 's', monitor: newMonitor('unifi') };
  assert.deepEqual(cleanNode({ ...base, address: '10.0.0.2' }).monitor, { type: 'unifi', timeout: 2 });
  assert.equal(cleanNode(base).monitor, undefined);
  assert.deepEqual(cleanNode({ ...base, monitor: { ...newMonitor('unifi'), target: '10.0.0.3' } }).monitor,
    { type: 'unifi', target: '10.0.0.3', timeout: 2 });
});
