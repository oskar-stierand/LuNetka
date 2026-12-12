import { test } from 'node:test';
import assert from 'node:assert/strict';
import { cleanMonitor, cleanNode, descendants, newMonitor, siteOf } from '../src/lib/editing.js';

test('cleanMonitor drops empty values and converts numbers', () => {
  assert.deepEqual(cleanMonitor({ type: 'ping', target: '', port: '443', timeout: '2' }), { type: 'ping', port: 443, timeout: 2 });
  assert.deepEqual(cleanMonitor({ type: 'home_assistant', entity: 'sensor.x', down_states: 'off, unavailable' }),
    { type: 'home_assistant', entity: 'sensor.x', down_states: ['off', 'unavailable'] });
  assert.equal(cleanMonitor(null), undefined);
  assert.equal(cleanMonitor({ type: '' }), undefined);
  assert.equal(newMonitor('none'), null);
});

test('cleanNode for root and child nodes', () => {
  assert.deepEqual(cleanNode({ id: 'net', type: 'internet', name: ' Internet ', site: 'home', parent: '', link: { kind: 'cable' } }),
    { id: 'net', type: 'internet', name: 'Internet', site: 'home' });
  assert.deepEqual(
    cleanNode({ id: 'nas', type: 'nas', name: 'NAS', parent: 'r', site: '', link: { kind: 'wifi', label: ' ' },
      address: '10.0.0.2', meta: '', hub: false, fieldRows: [['Model', 'X'], ['', 'ignored']],
      monitor: { type: 'ping', target: '', port: '', timeout: 2 } }),
    { id: 'nas', type: 'nas', name: 'NAS', parent: 'r', link: { kind: 'wifi' }, address: '10.0.0.2',
      fields: { Model: 'X' }, monitor: { type: 'ping', timeout: 2 } });
});

test('descendants and siteOf', () => {
  const nodes = [{ id: 'a', site: 's' }, { id: 'b', parent: 'a' }, { id: 'c', parent: 'b' }, { id: 'd', site: 't' }];
  assert.deepEqual([...descendants(nodes, 'a')].sort(), ['a', 'b', 'c']);
  assert.equal(siteOf(nodes, 'c'), 's');
  assert.equal(siteOf(nodes, 'd'), 't');
});
