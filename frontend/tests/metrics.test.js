import { test } from 'node:test';
import assert from 'node:assert/strict';
import { metricsUrl, newToken, scrapeTarget } from '../src/lib/metrics.js';

test('metricsUrl follows the page address, also under a subpath', () => {
  assert.equal(metricsUrl('http://nas:8467/#/settings'), 'http://nas:8467/metrics');
  assert.equal(metricsUrl('https://home.example.com/luneta/#/settings'), 'https://home.example.com/luneta/metrics');
  assert.equal(metricsUrl('https://h/luneta/?x=1#/'), 'https://h/luneta/metrics');
});

test('scrapeTarget splits the address for prometheus.yml', () => {
  assert.deepEqual(scrapeTarget('https://home.example.com/luneta/metrics'),
    { scheme: 'https', target: 'home.example.com', path: '/luneta/metrics' });
  assert.deepEqual(scrapeTarget('http://nas:8467/metrics'), { scheme: 'http', target: 'nas:8467', path: '/metrics' });
});

test('newToken is 43 url-safe characters and random', () => {
  const a = newToken();
  assert.match(a, /^[A-Za-z0-9_-]{43}$/);
  assert.notEqual(a, newToken());
  const zeros = { getRandomValues: (arr) => arr };
  assert.equal(newToken(zeros), 'A'.repeat(43));
});
