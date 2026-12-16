import test from 'node:test';
import assert from 'node:assert/strict';
import { applyScanToSite } from '../src/lib/discover.js';
import { applyPairs, matchText, needsAction, pairCandidates, SURE_MATCH, unpair, wizardItems } from '../src/lib/tailnet.js';
import { buildConfig, newAnswers, newDevice } from '../src/lib/wizard.js';

const LABELS = {
  network: 'Net', site: 'Site', internet: 'Internet', router: 'Router', switch: 'Switch', ap: 'AP', tailscale: 'Tailscale',
  internetKind: { fiber: 'Fiber' },
};

function scanned() {
  const answers = newAnswers({ siteName: 'Home' });
  applyScanToSite(answers.sites[0], [
    { ip: '192.168.0.1', name: 'Router', type: 'router', hostname: 'router.lan', ports: [] },
    { ip: '192.168.0.210', name: 'truenas', type: 'nas', hostname: 'truenas.lan', ports: [] },
    { ip: '192.168.0.50', name: 'Pi .50', type: 'pi', ports: [] },
  ], '192.168.0.1', newDevice);
  return answers;
}

const NAS_PAIR = { match: 'lan', peer: { name: 'truenas', ip: '100.70.10.10', dns: 'truenas.tail.ts.net', online: true } };

test('pairCandidates: every addressed wizard device, with the host name from the scan', () => {
  const a = scanned();
  const c = pairCandidates(a.sites);
  assert.deepEqual(c.map((x) => [x.address, x.hostname]),
    [['192.168.0.1', 'router.lan'], ['192.168.0.210', 'truenas.lan'], ['192.168.0.50', null]]);
  assert.equal(c[0].key, `${a.sites[0].key}:router`);
  assert.equal(c[1].key, a.sites[0].devices[0].key);
});

test('applyPairs sets tailscale, drops the tailnet-only duplicate, and buildConfig keeps it', () => {
  const a = scanned();
  a.tailscale.enabled = true;
  a.tailscale.devices.push({ key: 'x', name: 'truenas', type: 'nas', address: '100.70.10.10' },
    { key: 'y', name: 'phone', type: 'phone', address: '100.70.30.5' });
  const nasKey = a.sites[0].devices[0].key;
  applyPairs(a.sites, a.tailscale, [{ ...NAS_PAIR, key: nasKey }, { ...NAS_PAIR, key: 'gone' }]);
  assert.equal(a.sites[0].devices[0].tailscale, '100.70.10.10');
  assert.deepEqual(a.tailscale.devices.map((d) => d.key), ['y']);
  const cfg = buildConfig(a, LABELS);
  const nas = cfg.nodes.find((n) => n.address === '192.168.0.210');
  assert.equal(nas.tailscale, '100.70.10.10');
  assert.equal(nas.monitor.type, 'ping'); // still checked on the LAN; the VPN state comes on top
  assert.equal(cfg.nodes.filter((n) => n.type === 'nas').length, 1);
  assert.ok(!cfg.nodes.find((n) => n.address === '192.168.0.1').tailscale);
  // Tailscale switched off again: no pairing in the saved map
  a.tailscale.enabled = false;
  assert.ok(!buildConfig(a, LABELS).nodes.some((n) => n.tailscale));
  // undo
  unpair(a.sites, nasKey);
  assert.ok(!wizardItems(a.sites).some((x) => x.item.tailscale));
});

test('which matches are ticked and how they read', () => {
  assert.ok(SURE_MATCH.has('lan') && SURE_MATCH.has('hostname') && !SURE_MATCH.has('name'));
  assert.equal(matchText('lan'), 'tsmatch.same_lan');
  assert.equal(matchText('name'), 'tsmatch.same_name');
});

test('needsAction: a LAN or host-name match in Settings needs the user too', () => {
  const nodes = [{ id: 'nas', address: '192.168.0.210' }];
  assert.ok(needsAction({ node: 'nas', match: 'lan', linked: false, peer: { name: 'truenas' } }, nodes));
  assert.ok(!needsAction({ node: 'nas', match: 'lan', linked: false, peer: { name: 'truenas' } },
    [{ ...nodes[0], tailscale: '100.70.10.10' }]));
});
