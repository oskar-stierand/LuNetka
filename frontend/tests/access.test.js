import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  capsLockOn, codeComplete, formatCodeInput, needsHaPanel, newPasswordProblems, normalizeCode, secondsLeft, whereKey,
} from '../src/lib/access.js';

test('reset codes are typed loosely and compared strictly', () => {
  assert.equal(normalizeCode(' abcd-efgh '), 'ABCDEFGH');
  assert.equal(normalizeCode('abcd efgh'), 'ABCDEFGH');
  assert.equal(normalizeCode(null), '');
  assert.equal(formatCodeInput('abc'), 'ABC');
  assert.equal(formatCodeInput('abcd'), 'ABCD');
  assert.equal(formatCodeInput('abcde'), 'ABCD-E');
  assert.equal(formatCodeInput('abcd-efghXYZ'), 'ABCD-EFGH');
  assert.ok(codeComplete('abcd efgh'));
  assert.ok(!codeComplete('ABCD-EFG'));
});

test('new password problems', () => {
  assert.deepEqual(newPasswordProblems('short', 'short', 8), ['wizard.password.too_short']);
  assert.deepEqual(newPasswordProblems('long enough', 'long enougH', 8), ['wizard.password.mismatch']);
  assert.deepEqual(newPasswordProblems('long enough', 'long enough', 8), []);
  assert.deepEqual(newPasswordProblems('', '', 8), ['wizard.password.too_short']);
});

test('where the code is depends on the install', () => {
  assert.equal(whereKey('truenas'), 'login.reset.where_truenas');
  assert.equal(whereKey('macos'), 'login.reset.where_macos');
  assert.equal(whereKey('homeassistant'), 'login.reset.where_homeassistant');
  assert.equal(whereKey(undefined), 'login.reset.where_manual');
  assert.equal(whereKey('weird'), 'login.reset.where_manual');
});

test('lock countdown and caps lock', () => {
  assert.equal(secondsLeft(10_500, 10_000), 1);
  assert.equal(secondsLeft(70_000, 10_000), 60);
  assert.equal(secondsLeft(5_000, 10_000), 0);
  assert.equal(capsLockOn({ getModifierState: (k) => k === 'CapsLock' }), true);
  assert.equal(capsLockOn({}), false);
  assert.equal(capsLockOn(null), false);
});

test('the Home Assistant app sets its first password in the HA panel', () => {
  assert.ok(needsHaPanel({ install: 'homeassistant', password_set: false }));
  assert.ok(!needsHaPanel({ install: 'homeassistant', password_set: false, ingress: true }));
  assert.ok(!needsHaPanel({ install: 'homeassistant', password_set: true }));
  assert.ok(!needsHaPanel({ install: 'docker', password_set: false }));
  assert.ok(!needsHaPanel(null));
});
