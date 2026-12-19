import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  affectedSites, cardState, changeLine, changeSign, changedNodes, draftFromProposal, markProposalSaved,
  savedProposals, storedConversation,
} from '../src/lib/proposals.js';

// a fake translator: English-like texts so the lines read naturally in the asserts
const TEXTS = {
  'proposal.add_node': 'add {name}', 'proposal.under': 'under {parent}', 'proposal.in_site': 'in {site}',
  'proposal.socket': 'socket {socket}', 'proposal.no_socket': 'no fixed socket', 'proposal.remove_node': 'remove {name}',
  'proposal.add_site': 'add location {name}', 'proposal.remove_site': 'remove location {name}',
  'proposal.add_link': 'link {a} ↔ {b} ({kind})', 'proposal.remove_link': 'remove link {a} ↔ {b} ({kind})',
  'proposal.field.name': 'Name', 'proposal.field.address': 'Address', 'proposal.field.parent': 'Connected to',
  'proposal.field.monitor': 'Check', 'proposal.field.type': 'Type', 'proposal.field.hub': 'Hub',
  'proposal.field.position': 'Position',
  'link.cable': 'cable', 'link.wifi': 'Wi-Fi', 'link.tailscale': 'Tailscale',
  'monitor.ping': 'ping', 'monitor.none': 'not monitored', 'monitor.http': 'HTTP',
  'node_type.nas': 'NAS', 'node_type.server': 'server', 'common.yes': 'yes', 'common.no': 'no',
  'settings.position_bottom': 'bottom', 'settings.position_top': 'top',
};
const t = (k, p = {}) => (TEXTS[k] ?? k).replace(/\{(\w+)\}/g, (_, x) => p[x] ?? '');
const names = { switch: 'Switch', appletv: 'Apple TV', home: 'Home', nas: 'NAS', router: 'Router', lte: 'LTE' };
const line = (c) => { const l = changeLine(c, { t, names }); return `${l.sign} ${l.text}`; };

test('signs', () => {
  assert.equal(changeSign('add_node'), '+');
  assert.equal(changeSign('update_site'), '~');
  assert.equal(changeSign('remove_link'), '−');
});

test('an added device reads like the request', () => {
  assert.equal(line({ kind: 'add_node', node: 'printer', name: 'Printer', address: '192.168.0.50', parent: 'switch',
    link: 'cable', socket: 7, monitor: 'ping' }), '+ add Printer (192.168.0.50) under Switch, socket 7, ping');
  assert.equal(line({ kind: 'add_node', node: 'tab', name: 'Tablet', site: 'home', link: 'wifi', monitor: null }),
    '+ add Tablet in Home, Wi-Fi, not monitored');
});

test('a changed device lists its fields, link changes without a label', () => {
  assert.equal(line({ kind: 'update_node', node: 'appletv', name: 'Apple TV', fields: [
    { field: 'link.kind', from: 'wifi', to: 'cable' }, { field: 'link.socket', from: null, to: 3 }] }),
  '~ Apple TV: Wi-Fi → cable, socket 3');
  assert.equal(line({ kind: 'update_node', node: 'nas', name: 'NAS', fields: [
    { field: 'link.kind', from: null, to: 'wifi' }, { field: 'link.socket', from: 2, to: null }] }),
  '~ NAS: cable → Wi-Fi, no fixed socket');
  assert.equal(line({ kind: 'update_node', node: 'nas', name: 'NAS', fields: [
    { field: 'address', from: '10.0.0.5', to: '10.0.0.6' }, { field: 'parent', from: 'switch', to: 'router' },
    { field: 'monitor.type', from: 'ping', to: 'http' }, { field: 'monitor.url', from: null, to: 'http://x' },
    { field: 'hub', from: null, to: true }, { field: 'type', from: 'nas', to: 'server' }] }),
  '~ NAS: Connected to: Switch → Router, Address: 10.0.0.5 → 10.0.0.6, Check: ping → HTTP, Check · url: http://x, '
    + 'Hub: yes, Type: NAS → server');
  assert.equal(line({ kind: 'update_node', node: 'nas', name: 'NAS', fields: [{ field: 'monitor.type', from: 'ping', to: null }] }),
    '~ NAS: Check: ping → —');
});

test('removals, locations and extra links', () => {
  assert.equal(line({ kind: 'remove_node', node: 'cam', name: 'Camera' }), '− remove Camera');
  assert.equal(line({ kind: 'add_site', site: 'office', name: 'Office' }), '+ add location Office');
  assert.equal(line({ kind: 'update_site', site: 'home', name: 'Home', fields: [{ field: 'position', from: 'top', to: 'bottom' }] }),
    '~ Home: Position: top → bottom');
  assert.equal(line({ kind: 'add_link', a: 'nas', b: 'lte', link: 'tailscale' }), '+ link NAS ↔ LTE (Tailscale)');
  assert.equal(line({ kind: 'remove_link', a: 'nas', b: 'lte', link: 'tailscale' }), '− remove link NAS ↔ LTE (Tailscale)');
});

test('names come from the proposal, unknown ids stay ids', () => {
  assert.equal(line({ kind: 'add_node', node: 'x', name: 'X', parent: 'ghost', monitor: 'ping' }), '+ add X under ghost, ping');
});

const config = {
  sites: [{ id: 'home', name: 'Home' }, { id: 'cabin', name: 'Cabin' }],
  nodes: [{ id: 'net', site: 'home' }, { id: 'router', parent: 'net' }, { id: 'printer', parent: 'router' },
    { id: 'lte', site: 'cabin' }],
};

test('changed devices and the locations to open', () => {
  const changes = [{ kind: 'add_node', node: 'printer' }, { kind: 'update_node', node: 'lte' },
    { kind: 'remove_node', node: 'gone' }, { kind: 'update_site', site: 'home' }];
  assert.deepEqual([...changedNodes(changes)], ['printer', 'lte']);
  assert.deepEqual(affectedSites(changes, config), ['home', 'cabin']);
});

test('only an open proposal becomes the draft; the saved config is the conflict base', () => {
  const view = { id: 'p1', state: 'open', config: { version: 2, ...config } };
  const current = { state: 'ready', config: { version: 2, title: 'saved' } };
  const r = draftFromProposal(view, current);
  assert.deepEqual(r.draft.links, []);
  assert.equal(r.draft.alerts.failures, 3); // alert defaults filled in like Settings does
  assert.equal(r.loadedJson, JSON.stringify(current.config));
  r.draft.nodes.push({ id: 'new' }); // a copy: the proposal is not changed
  assert.equal(view.config.nodes.length, 4);
  for (const state of ['outdated', 'saved', 'discarded', 'superseded']) {
    assert.deepEqual(draftFromProposal({ ...view, state }, current), { state });
  }
  assert.deepEqual(draftFromProposal(null, current), { state: 'expired' });
});

test('card state and the tab-local saved marks', () => {
  assert.equal(cardState('open', false), 'open');
  assert.equal(cardState('outdated', true), 'saved');
  assert.equal(cardState(null, false), 'expired');
  const store = new Map();
  const storage = { getItem: (k) => store.get(k) ?? null, setItem: (k, v) => store.set(k, v) };
  assert.deepEqual([...savedProposals(storage)], []);
  markProposalSaved(storage, 'a');
  markProposalSaved(storage, 'b');
  assert.deepEqual([...savedProposals(storage)], ['a', 'b']);
  assert.equal(storedConversation(storage), null);
  storage.setItem('lunetka.assistant', JSON.stringify({ conversation: 'c1', messages: [] }));
  assert.equal(storedConversation(storage), 'c1');
  storage.setItem('lunetka.assistant', '{broken');
  assert.equal(storedConversation(storage), null);
});
