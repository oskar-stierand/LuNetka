// Helpers for the AI assistant panel (pure, tested with node --test).

export const MODEL_NAMES = {
  'claude-haiku-5-5': 'Claude Haiku 5.5',
  'claude-sonnet-5-5': 'Claude Sonnet 5.5',
  'claude-opus-5-5': 'Claude Opus 5.5',
};

/** Split a streamed NDJSON body: feed chunks, get the complete events, keep the rest. */
export function ndjsonSplitter() {
  let rest = '';
  return {
    push(chunk) {
      rest += chunk;
      const lines = rest.split('\n');
      rest = lines.pop();
      return lines.filter((l) => l.trim()).map((l) => JSON.parse(l));
    },
    end() {
      const last = rest.trim();
      rest = '';
      return last ? [JSON.parse(last)] : [];
    },
  };
}

const escape = (s) => s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;')
  .replace(/'/g, '&#39;');

function inline(s) {
  // the text is escaped first, so only the markup added here is HTML
  return escape(s)
    .replace(/`([^`]+)`/g, '<code>$1</code>')
    .replace(/\*\*([^*]+)\*\*/g, '<b>$1</b>');
}

/**
 * The small Markdown subset the assistant uses → safe HTML: paragraphs, `- ` and `1. `
 * lists, `#` headings (bold), ``` code blocks, `code` and **bold**. Everything is
 * escaped; no links, images or raw HTML (an AI answer can quote names set by
 * anyone on the network).
 */
export function renderMarkdown(text) {
  const out = [];
  let list = null; // 'ul' | 'ol'
  let para = [];
  let code = null;
  const flushPara = () => {
    if (para.length) out.push(`<p>${para.map(inline).join('<br>')}</p>`);
    para = [];
  };
  const closeList = () => {
    if (list) out.push(`</${list}>`);
    list = null;
  };
  for (const line of String(text || '').split('\n')) {
    if (code !== null) {
      if (line.trim().startsWith('```')) {
        out.push(`<pre><code>${escape(code.join('\n'))}</code></pre>`);
        code = null;
      } else code.push(line);
      continue;
    }
    if (line.trim().startsWith('```')) {
      flushPara();
      closeList();
      code = [];
      continue;
    }
    const bullet = line.match(/^\s*[-*•]\s+(.*)$/);
    const num = line.match(/^\s*\d+[.)]\s+(.*)$/);
    const head = line.match(/^\s*#{1,6}\s+(.*)$/);
    if (bullet || num) {
      flushPara();
      const kind = bullet ? 'ul' : 'ol';
      if (list !== kind) {
        closeList();
        out.push(`<${kind}>`);
        list = kind;
      }
      out.push(`<li>${inline((bullet || num)[1])}</li>`);
    } else if (head) {
      flushPara();
      closeList();
      out.push(`<p><b>${inline(head[1])}</b></p>`);
    } else if (!line.trim()) {
      flushPara();
      closeList();
    } else {
      closeList();
      para.push(line);
    }
  }
  if (code !== null) out.push(`<pre><code>${escape(code.join('\n'))}</code></pre>`);
  flushPara();
  closeList();
  return out.join('');
}

/** Translation key + params for a tool event ("checking the status of NAS…"). */
export function toolLabel(ev, nameOf = (id) => id) {
  const key = `assistant.tool_${ev.name}`;
  return ev.node ? { key: `${key}_node`, params: { name: nameOf(ev.node) } } : { key, params: {} };
}

/** "$0.0012" (at least two significant digits; "< $0.0001" for tiny amounts). */
export function formatCost(usd) {
  if (usd == null) return '';
  if (usd < 0.0001) return '< $0.0001';
  return `$${usd < 0.01 ? usd.toPrecision(2) : usd.toFixed(3)}`;
}

/** Keys of the suggested first questions, with or without a device in context. */
export const SUGGESTIONS = {
  device: ['assistant.ask_why_down', 'assistant.ask_behind', 'assistant.ask_how_connected'],
  general: ['assistant.ask_offline', 'assistant.ask_unmonitored', 'assistant.ask_tailscale'],
};
