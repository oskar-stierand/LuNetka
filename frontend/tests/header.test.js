import { test } from 'node:test';
import assert from 'node:assert/strict';
import { TITLE_MIN, headerLayout, menuActions, visibleActions } from '../src/lib/header.js';

// widths close to the real Czech header of a logged-in admin
const base = { gap: 18, brand: 183, title: 200, right: { full: 890, icons: 500, menu: 160 } };
const at = (avail, over = {}) => headerLayout({ ...base, avail, ...over });

test('the richest layout that fits, the name on the first row while it can', () => {
  assert.deepEqual(at(1700), { mode: 'full', titleBelow: false, claim: true });
  // full needs brand + gap + 160 + gap + 890 = 1269
  assert.equal(at(1269).mode, 'full');
  assert.equal(at(1268).mode, 'icons');
  assert.equal(at(879).mode, 'icons'); // 183 + 18 + 160 + 18 + 500
  assert.deepEqual(at(878), { mode: 'menu', titleBelow: false, claim: true });
  assert.deepEqual(at(539), { mode: 'menu', titleBelow: false, claim: true });
});

test('then the name moves to a second row, the claim goes last', () => {
  // menu with the name needs 183 + 18 + 160 + 18 + 160 = 539
  assert.deepEqual(at(538), { mode: 'menu', titleBelow: true, claim: true });
  assert.deepEqual(at(361), { mode: 'menu', titleBelow: true, claim: true }); // 183 + 18 + 160
  assert.deepEqual(at(360), { mode: 'menu', titleBelow: true, claim: false });
});

test('few buttons (a visitor) keep their text where an admin would not', () => {
  const visitor = { right: { full: 420, icons: 250, menu: 150 } };
  assert.equal(at(1000).mode, 'icons');
  assert.deepEqual(at(1000, visitor), { mode: 'full', titleBelow: false, claim: true });
});

test('a short name needs only its own width; no name never sits below', () => {
  assert.equal(at(1198, { title: 90 }).mode, 'icons'); // 183 + 18 + 90 + 18 + 890 = 1199
  assert.equal(at(1199, { title: 90 }).mode, 'full');
  assert.equal(TITLE_MIN, 160);
  assert.deepEqual(at(400, { title: 0 }), { mode: 'menu', titleBelow: false, claim: true });
  assert.equal(at(1100, { title: 0 }).mode, 'full'); // 183 + 18 + 890
});

test('primary actions stay in the row in the menu mode, the rest go into the menu', () => {
  const acts = [{ id: 'ai', primary: true }, { id: 'review' }, { id: 'log', primary: true }, { id: 'settings' }];
  assert.deepEqual(visibleActions(acts, 'full').map((a) => a.id), ['ai', 'review', 'log', 'settings']);
  assert.deepEqual(visibleActions(acts, 'icons').map((a) => a.id), ['ai', 'review', 'log', 'settings']);
  assert.deepEqual(visibleActions(acts, 'menu').map((a) => a.id), ['ai', 'log']);
  assert.deepEqual(menuActions(acts, 'menu').map((a) => a.id), ['review', 'settings']);
  assert.deepEqual(menuActions(acts, 'icons'), []);
});
