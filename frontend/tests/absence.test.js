import test from 'node:test';
import assert from 'node:assert/strict';
import { askedAbout, isAbsent, lastSeen, pendingAbsence, stateOf } from '../src/lib/absence.js';
import { cleanNode, mayLeave } from '../src/lib/editing.js';
import { entryText, groupOf } from '../src/lib/netlog.js';
import { stateCounts } from '../src/lib/sites.js';

const now = new Date(2026, 11, 23, 18, 0).getTime();
const at = (...d) => new Date(...d).getTime() / 1000;
const away = { state: 'unknown', reason: 'absent_long', absent: { last: at(2026, 11, 9, 8, 12), asked: 77 } };

test('an absent device has a state of its own', () => {
  assert.equal(stateOf(away), 'absent');
  assert.equal(stateOf({ state: 'unknown', reason: 'poll_error' }), 'unknown');
  assert.equal(stateOf(undefined), undefined);
  assert.ok(isAbsent({ reason: 'absent' }) && !isAbsent(null));
  const nodes = [{ id: 'a', monitor: {} }, { id: 'b', monitor: {} }];
  assert.deepEqual(stateCounts(nodes, { a: away, b: { state: 'down' } }), { total: 2, online: 0, down: 1, unknown: 0, absent: 1, untracked: 0 });
});

test('only the waiting question can be answered', () => {
  const e = { kind: 'absent_long', node: 'a', params: { asked: 77, days: 14 } };
  assert.ok(pendingAbsence(e, { a: away }));
  assert.ok(!pendingAbsence({ ...e, params: { asked: 5 } }, { a: away }));
  assert.ok(!pendingAbsence(e, { a: { ...away, absent: { last: 1, asked: null } } }));
  assert.ok(!pendingAbsence(e, { a: { state: 'online', reason: 'reachable' } }));
  assert.equal(askedAbout({ state: 'unknown', reason: 'absent' }), null); // not logged in
  assert.equal(groupOf('absent_long'), 'state');
  assert.equal(entryText(e, { locale: 'cs' }).params.duration, '14 dnů');
});

test('last seen: the time today, else with the date', () => {
  const s = (ts) => ({ reason: 'absent', absent: { last: ts } });
  assert.equal(lastSeen(s(at(2026, 11, 23, 8, 12)), 'cs', now), '8:12');
  assert.match(lastSeen(s(at(2026, 11, 9, 8, 12)), 'cs', now), /^9\. 12\.\D+8:12$/);
  assert.match(lastSeen(s(at(2025, 11, 9, 8, 12)), 'cs', now), /2025/);
  assert.equal(lastSeen(s(null), 'cs', now), '');
});

test('the switch: by type, not for a device that should run all the time', () => {
  assert.ok(mayLeave({ type: 'phone' }) && !mayLeave({ type: 'nas' }) && !mayLeave({ type: 'laptop', always_on: true }));
  const node = (type, x) => cleanNode({ id: 'x', name: 'X', parent: 'r', type, ...x });
  assert.ok(!('may_leave' in node('phone', { may_leave: true })));
  assert.equal(node('phone', { may_leave: false }).may_leave, false);
  assert.equal(node('laptop', { always_on: true, may_leave: true }).may_leave, true);
});
