import test from 'node:test';
import assert from 'node:assert/strict';
import { confirmedNodes } from '../src/lib/discover.js';
import { cleanNode } from '../src/lib/editing.js';
import { fittingKind } from '../src/lib/links.js';
import { portPlan } from '../src/lib/sockets.js';
import { canPull } from '../src/lib/wiring.js';

test('a VM or container under a device that can run it is linked as running on it', () => {
  assert.equal(fittingKind('cable', 'vm', 'nas'), 'virtual');
  assert.equal(fittingKind(undefined, 'container', 'vm'), 'virtual');
  assert.equal(fittingKind('cable', 'vm', 'switch'), 'cable');
  assert.equal(fittingKind('virtual', 'vm', 'router'), 'cable');
  assert.equal(fittingKind('virtual', 'server', 'nas'), 'cable');
  assert.equal(fittingKind('wifi', 'laptop', 'ap'), 'wifi');
  assert.equal(fittingKind('wifi', 'vm', 'nas'), 'virtual'); // was guessed to be a phone
  assert.equal(fittingKind('wifi', 'vm', 'ap'), 'wifi');
});

test('it takes no port and there is no cable to pull', () => {
  const nas = { id: 'nas', type: 'nas', ports: { lan: 2 } };
  const vm = { id: 'vm', type: 'vm', name: 'VM', parent: 'nas', link: { kind: 'virtual' } };
  const plan = portPlan(nas, [nas, vm]);
  assert.equal(plan.used, 0);
  assert.deepEqual(plan.over, []);
  assert.equal(canPull(vm), false);
  assert.deepEqual(cleanNode(vm).link, { kind: 'virtual' });
});

test('a found VM put under a NAS runs on it, under a switch it stays on a cable', () => {
  const nodes = [{ id: 'nas', type: 'nas' }, { id: 'sw', type: 'switch' }];
  const row = (parentKey) => [{ ip: '192.168.1.55', name: 'VM', type: 'vm', confirmed: true, parentKey, answers_ping: true }];
  assert.equal(confirmedNodes(row('node:nas'), [], 'sw', nodes)[0].link.kind, 'virtual');
  assert.equal(confirmedNodes(row('node:sw'), [], 'sw', nodes)[0].link.kind, 'cable');
});
