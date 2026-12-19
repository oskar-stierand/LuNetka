import { test } from 'node:test';
import assert from 'node:assert/strict';
import { peekNext, canHover } from '../src/lib/peek.js';

test('resting at the edge opens a peek only when the left slot is free', () => {
  assert.deepEqual(peekNext(null, 'edge', true), { mode: 'peek', action: 'open' });
  assert.deepEqual(peekNext(null, 'edge', false), { mode: null, action: null });
});

test('an unused peek closes when the pointer leaves', () => {
  assert.deepEqual(peekNext('peek', 'leave'), { mode: null, action: 'close' });
});

test('using the chat pins it: leaving no longer closes it', () => {
  const { mode } = peekNext('peek', 'interact');
  assert.equal(mode, 'pinned');
  assert.deepEqual(peekNext(mode, 'leave'), { mode: 'pinned', action: null });
});

test('a click into the map closes a peeked or pinned chat', () => {
  assert.deepEqual(peekNext('peek', 'map'), { mode: null, action: 'close' });
  assert.deepEqual(peekNext('pinned', 'map'), { mode: null, action: 'close' });
});

test('a chat opened with the header button is not a peek', () => {
  assert.deepEqual(peekNext(null, 'leave'), { mode: null, action: null });
  assert.deepEqual(peekNext(null, 'map'), { mode: null, action: null });
  assert.deepEqual(peekNext(null, 'interact'), { mode: null, action: null });
});

test('closing another way resets the peek', () => {
  assert.deepEqual(peekNext('pinned', 'closed'), { mode: null, action: null });
});

test('canHover needs a fine hovering pointer', () => {
  assert.equal(canHover({ matchMedia: () => ({ matches: true }) }), true);
  assert.equal(canHover({ matchMedia: () => ({ matches: false }) }), false);
  assert.equal(canHover(undefined), false);
});
