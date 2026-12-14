import { test } from 'node:test';
import assert from 'node:assert/strict';
import { formatCost, ndjsonSplitter, renderMarkdown, toolLabel } from '../src/lib/assistant.js';

test('ndjson splitter keeps partial lines until they are complete', () => {
  const s = ndjsonSplitter();
  assert.deepEqual(s.push('{"type":"text","te'), []);
  assert.deepEqual(s.push('xt":"Hi"}\n{"type":"do'), [{ type: 'text', text: 'Hi' }]);
  assert.deepEqual(s.push('ne"}\n\n'), [{ type: 'done' }]);
  assert.deepEqual(s.push('{"type":"x"}'), []);
  assert.deepEqual(s.end(), [{ type: 'x' }]);
});

test('markdown subset: paragraphs, lists, bold, code', () => {
  assert.equal(renderMarkdown('Hello **NAS**\nline two'), '<p>Hello <b>NAS</b><br>line two</p>');
  assert.equal(renderMarkdown('- a\n- `b`\n\n1. one\n2. two'),
    '<ul><li>a</li><li><code>b</code></li></ul><ol><li>one</li><li>two</li></ol>');
  assert.equal(renderMarkdown('## Title\n```\nx < 1\n```'), '<p><b>Title</b></p><pre><code>x &lt; 1</code></pre>');
});

test('markdown never passes HTML through', () => {
  const html = renderMarkdown('<img src=x onerror=alert(1)> **<script>** [a](javascript:x) `<b>`');
  assert.ok(!html.includes('<img') && !html.includes('<script') && !html.includes('href'));
  assert.ok(html.includes('&lt;img') && html.includes('<code>&lt;b&gt;</code>'));
});

test('tool labels and costs', () => {
  assert.deepEqual(toolLabel({ name: 'ping', node: 'nas' }, () => 'NAS'),
    { key: 'assistant.tool_ping_node', params: { name: 'NAS' } });
  assert.deepEqual(toolLabel({ name: 'get_status', node: null }), { key: 'assistant.tool_get_status', params: {} });
  assert.equal(formatCost(0.00002), '< $0.0001');
  assert.equal(formatCost(0.00123), '$0.0012');
  assert.equal(formatCost(0.0456), '$0.046');
});
