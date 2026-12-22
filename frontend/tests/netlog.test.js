import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  badge, dayGroups, duration, entryText, filterEntries, foldFlaps, groupOf, latestId, mergeEntries, readSeen,
  relTime, SEEN_KEY, startSeen, unreadCount, writeSeen,
} from '../src/lib/netlog.js';

const e = (id, kind, extra = {}) => ({ id, ts: 1000 + id * 60, kind, node: 'pc', site: 'home', source: null, params: {}, ...extra });

function memory() {
  const m = new Map();
  return { getItem: (k) => (m.has(k) ? m.get(k) : null), setItem: (k, v) => m.set(k, String(v)), m };
}

test('seen mark: per browser, separate for the demo, survives broken storage', () => {
  const s = memory();
  assert.equal(readSeen(s), null);
  writeSeen(s, 42);
  writeSeen(s, 7, true);
  assert.equal(readSeen(s), 42);
  assert.equal(readSeen(s, true), 7);
  assert.equal(s.m.get(SEEN_KEY), '42');
  const broken = { getItem: () => { throw new Error('no'); }, setItem: () => { throw new Error('no'); } };
  assert.equal(readSeen(broken), null);
  assert.doesNotThrow(() => writeSeen(broken, 1));
  s.setItem(SEEN_KEY, 'garbage');
  assert.equal(readSeen(s), null);
});

test('a browser that never opened the log starts with nothing unread', () => {
  const list = [e(5, 'down'), e(3, 'up'), e(1, 'down')];
  assert.equal(latestId(list), 5);
  assert.equal(latestId([]), 0);
  assert.equal(startSeen(null, list), 5);
  assert.equal(startSeen(2, list), 2);
  assert.equal(startSeen(null, []), 0);
});

test('the demo starts with its few newest entries unread', () => {
  const list = [e(9, 'down'), e(7, 'up'), e(5, 'down'), e(3, 'up'), e(1, 'down')];
  assert.equal(unreadCount(list, startSeen(null, list, 2)), 2);
  assert.equal(unreadCount(list, startSeen(null, list, 9)), 5); // fewer entries than asked: all unread
  assert.equal(startSeen(4, list, 2), 4); // a stored mark wins
  assert.equal(startSeen(null, [], 2), 0);
});

test('unread = entries newer than the seen mark; the badge caps at 99+', () => {
  const list = [e(5, 'down'), e(3, 'up'), e(1, 'down')];
  assert.equal(unreadCount(list, 3), 1);
  assert.equal(unreadCount(list, 0), 3);
  assert.equal(unreadCount(list, 5), 0);
  assert.equal(unreadCount(list, null), 0);
  assert.equal(badge(0), '');
  assert.equal(badge(7), '7');
  assert.equal(badge(100), '99+');
});

test('merging live updates and older pages: unique, newest first, capped', () => {
  const cur = [e(4, 'down'), e(3, 'up')];
  assert.deepEqual(mergeEntries(cur, [e(6, 'up'), e(5, 'down'), e(4, 'down')]).map((x) => x.id), [6, 5, 4, 3]);
  assert.deepEqual(mergeEntries(cur, [e(2, 'up'), e(1, 'down')]).map((x) => x.id), [4, 3, 2, 1]);
  assert.deepEqual(mergeEntries(cur, [e(9, 'up')], 2).map((x) => x.id), [9, 4]);
  assert.deepEqual(mergeEntries([], undefined), []);
});

test('filters by kind group and site', () => {
  const list = [e(1, 'down'), e(2, 'node_added', { site: 'cabin' }), e(3, 'ports_opened'), e(4, 'reboot', { site: 'cabin' })];
  assert.equal(groupOf('reboot'), 'state');
  assert.equal(groupOf('socket_changed'), 'config');
  assert.equal(groupOf('ports_closed'), 'ports');
  assert.equal(groupOf('something_new'), 'config');
  assert.deepEqual(filterEntries(list, { groups: new Set(['state']) }).map((x) => x.id), [1, 4]);
  assert.deepEqual(filterEntries(list, { site: 'cabin' }).map((x) => x.id), [2, 4]);
  assert.deepEqual(filterEntries(list, { groups: new Set(['config', 'ports']), site: 'home' }).map((x) => x.id), [3]);
  assert.equal(filterEntries(list).length, 4);
});

test('day groups: today, yesterday, older dates; order kept', () => {
  const day = (ts) => `d${Math.floor(ts / 86400)}`; // UTC days, independent of the machine's zone
  const now = 10 * 86400 + 3600;
  const list = [{ id: 4, ts: now - 60 }, { id: 3, ts: now - 7200 }, { id: 2, ts: 9 * 86400 + 5 }, { id: 1, ts: 3 * 86400 }];
  const g = dayGroups(list, now, day);
  assert.deepEqual(g.map((x) => [x.day, x.rel, x.entries.map((y) => y.id)]),
    [['d10', 'today', [4]], ['d9', 'yesterday', [3, 2]], ['d3', null, [1]]]);
  assert.deepEqual(dayGroups([], now, day), []);
});

test('a flapping device is folded into one row; others stay', () => {
  const cam = (id, kind, params = {}) => e(id, kind, { node: 'cam', params: { name: 'Camera', ...params } });
  const list = [
    cam(9, 'up', { duration_s: 60 }), cam(8, 'down'), e(7, 'node_added'), cam(6, 'up', { duration_s: 120 }), cam(5, 'down'),
    cam(4, 'up', { duration_s: 60 }), cam(3, 'down'), e(2, 'down'), e(1, 'up'),
  ];
  const rows = foldFlaps(list);
  assert.deepEqual(rows.map((r) => r.type), ['flaps', 'entry', 'entry', 'entry']);
  assert.equal(rows[0].count, 3);
  assert.equal(rows[0].downtime_s, 240);
  assert.equal(rows[0].name, 'Camera');
  assert.equal(rows[0].id, 9);
  assert.equal(rows[0].entries.length, 6);
  // two outages are not flapping
  assert.ok(foldFlaps(list.slice(2)).every((r) => r.type === 'entry'));
  assert.ok(foldFlaps(list, 4).every((r) => r.type === 'entry'));
});

test('relative time', () => {
  assert.deepEqual(relTime(1000, 1030), { key: 'now', n: 0 });
  assert.deepEqual(relTime(1000, 1000 + 5 * 60 + 10), { key: 'min', n: 5 });
  assert.deepEqual(relTime(1000, 1000 + 2 * 3600), { key: 'h', n: 2 });
  assert.deepEqual(relTime(1000, 1000 + 7 * 3600), { key: 'time', n: 0 });
  assert.deepEqual(relTime(2000, 1000), { key: 'now', n: 0 }); // a clock a little ahead
});

test('durations in words', () => {
  assert.equal(duration(45), '45 seconds');
  assert.equal(duration(125), '2 minutes');
  assert.equal(duration(3 * 3600 + 5), '3 hours');
  assert.equal(duration(3 * 86400), '3 days');
  assert.equal(duration(null), '');
});

test('entry text: keys and translated codes inside', () => {
  const t = (k) => `T(${k})`;
  const nameOf = (id) => ({ sw: 'Switch' })[id] || id;
  const txt = (kind, params, extra = {}) => entryText(e(1, kind, { params, ...extra }), { t, nameOf });
  assert.deepEqual(txt('down', { name: 'PC', reason: 'unreachable' }), { key: 'log.kind.down', params: { name: 'PC', reason: 'unreachable' } });
  assert.equal(txt('up', { name: 'PC', duration_s: 120 }).key, 'log.kind.up_after');
  assert.equal(txt('up', { name: 'PC', duration_s: 120 }).params.duration, '2 minutes');
  assert.equal(txt('up', { name: 'PC' }).key, 'log.kind.up');
  assert.equal(txt('reboot', { name: 'AP', previous_uptime_s: 3 * 86400 }).key, 'log.kind.reboot_after');
  assert.equal(txt('node_added', { name: 'TV', parent: 'sw' }).params.parent, 'Switch');
  assert.equal(txt('node_added', { name: 'Net' }).key, 'log.kind.node_added_root');
  assert.deepEqual(txt('link_changed', { name: 'PC', from: 'cable', to: 'wifi' }).params,
    { name: 'PC', from: 'T(link.cable)', to: 'T(link.wifi)' });
  assert.deepEqual(txt('monitor_changed', { name: 'PC', to: 'ping' }).params,
    { name: 'PC', from: 'T(monitor.none)', to: 'T(monitor.ping)' });
  assert.equal(txt('node_type_changed', { name: 'PC', from: 'desktop', to: 'laptop' }).params.to, 'T(node_type.laptop)');
  assert.equal(txt('socket_changed', { name: 'PC', parent_name: 'Switch', to: 3 }).key, 'log.kind.socket_changed');
  assert.equal(txt('socket_changed', { name: 'PC', parent_name: 'Switch', from: 3 }).key, 'log.kind.socket_auto');
  const moved = txt('node_moved', { name: 'PC', from_parent: 'sw', to_parent: 'r', to_name: 'Router' }).params;
  assert.equal(moved.from, 'Switch');
  assert.equal(moved.to, 'Router');
  assert.deepEqual(txt('ports_opened', { name: 'NAS', ports: [22, 443] }).params, { name: 'NAS', ports: '22, 443', count: 2 });
  const weekly = txt('weekly_summary', { availability: 99.25, period: 'weekly' }, { node: null });
  assert.equal(weekly.key, 'log.kind.weekly_summary');
  assert.equal(weekly.params.availability, '99.3');
  assert.equal(weekly.params.outages, 0);
  assert.equal(txt('weekly_summary', { availability: null, period: 'manual' }).key, 'log.kind.weekly_summary_manual');
  assert.equal(groupOf('weekly_summary'), 'summary');
  // no name in the entry: the device's current name
  assert.equal(entryText({ id: 1, kind: 'down', node: 'sw', params: {} }, { nameOf }).params.name, 'Switch');
});

test('a new device from the client lists: name, vendor or MAC, with or without a parent', () => {
  const nameOf = (id) => ({ router: 'Archer' })[id] || id;
  const txt = (params) => entryText({ id: 1, kind: 'client_new', params }, { nameOf });
  assert.deepEqual(txt({ name: 'Pixel-7', ip: '192.168.1.77', parent: 'router' }),
    { key: 'log.kind.client_new', params: { name: 'Pixel-7', ip: '192.168.1.77', parent: 'Archer' } });
  assert.equal(txt({ ip: '192.168.1.77', vendor: 'Espressif', mac: 'aa:00:00:00:00:01' }).params.name, 'Espressif');
  const bare = txt({ ip: '192.168.1.77', mac: 'aa:00:00:00:00:01' });
  assert.equal(bare.key, 'log.kind.client_new_root');
  assert.equal(bare.params.name, 'aa:00:00:00:00:01');
  assert.equal(groupOf('client_new'), 'clients');
  assert.equal(groupOf('clients_new_many'), 'clients');
});

test('an integration that stopped answering, came back, and a missing entity', () => {
  const t = (k, p) => `${k}${p ? JSON.stringify(p) : ''}`;
  const down = entryText({ kind: 'integration_down', node: null, params: { integration: 'home_assistant', reason: 'integration_unreachable', count: 3 } }, { t });
  assert.equal(down.key, 'log.kind.integration_down');
  assert.equal(down.params.count, 3);
  assert.equal(down.params.reason, 'reason.integration_unreachable{"integration":"integration.home_assistant"}');
  assert.equal(entryText({ kind: 'integration_up', params: { integration: 'truenas' } }, { t }).key, 'log.kind.integration_up');
  const up = entryText({ kind: 'integration_up', params: { integration: 'truenas', duration_s: 120 } }, { t });
  assert.equal(up.key, 'log.kind.integration_up_after');
  assert.equal(up.params.duration, '2 minutes');
  const gone = entryText({ kind: 'unwatched', node: 'pc', params: { name: 'Plug', reason: 'entity_not_found', entity: 'switch.a' } }, { t });
  assert.equal(gone.params.reason, 'reason.entity_not_found{"entity":"switch.a"}');
  assert.equal(groupOf('integration_down'), 'state');
});
