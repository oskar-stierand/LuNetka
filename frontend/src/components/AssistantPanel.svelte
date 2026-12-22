<script>
  // The AI assistant: a chat panel on the LEFT, the mirror image of the device drawer
  // on the right (same colours, shadow and slide-in). On a desktop both can be open;
  // on a phone it covers the screen and App keeps only one panel open at a time.
  // The chat is kept in sessionStorage (this tab only); the server keeps the
  // conversation in memory and answers `assistant_expired` after a restart.
  import { onDestroy, untrack } from 'svelte';
  import { api, ApiError } from '../lib/api.js';
  import { i18n, t } from '../lib/i18n.svelte.js';
  import { MODEL_NAMES, SUGGESTIONS, formatCost, renderMarkdown, toolLabel } from '../lib/assistant.js';
  import ProposalCard from './ProposalCard.svelte';

  /** open; node: the device in context (object) or null; nameOf(id); onclose;
   *  onback: return to where this was opened from (phone: the device detail; the review's
   *  "Explain with AI": the review), labelled backLabel;
   *  onclearnode: drop the device context; drawerOpen: Escape is the drawer's first;
   *  prompt: {text, n} a question to ask at once in a new chat (a new `n` asks again);
   *  onproposal(id): open a config change proposal in Settings (null: no Settings, the demo);
   *  oninteract: a pointer down or a key inside (App's peek from the left edge, lib/peek.js);
   *  setup: null (the chat) | 'setup' (the assistant is off: how to turn it on, onsetup opens
   *  Settings → Integrations) | 'login' (on, but for the admin only: onlogin) */
  let { open = false, node = null, nameOf = (id) => id, onclose, onback = null, onclearnode,
    drawerOpen = false, prompt = null, backLabel = '', onproposal = null,
    oninteract = null, setup = null, onsetup = null, onlogin = null } = $props();

  const STORE = 'lunetka.assistant';
  const saved = (() => {
    try { return JSON.parse(sessionStorage.getItem(STORE)) || {}; } catch { return {}; }
  })();
  let conversation = $state(saved.conversation || null);
  let model = $state(saved.model || null);
  // {role: 'user'|'assistant', text, node?, tools?, proposals?, error?, cost?}
  let messages = $state(saved.messages || []);
  let input = $state('');
  let busy = $state(false);
  let controller = null;
  let list = $state();
  let field = $state();

  $effect(() => {
    try {
      sessionStorage.setItem(STORE, JSON.stringify({ conversation, model, messages: $state.snapshot(messages) }));
    } catch {
      /* storage full or blocked: the chat just does not survive a reload */
    }
  });

  // leaving the map (Settings, the device list) must not leave a reply streaming and billed
  onDestroy(() => controller?.abort());

  // keep the newest text in view while it streams
  $effect(() => {
    void messages.length;
    void messages.at(-1)?.text;
    if (list) list.scrollTop = list.scrollHeight;
  });

  $effect(() => {
    if (open && !setup) setTimeout(() => field?.focus(), 230); // after the slide-in
  });

  function errorText(reason, params = {}) {
    return t(`reason.${reason}`, params);
  }

  async function send(text = input) {
    text = text.trim();
    if (!text || busy) return;
    input = '';
    messages.push({ role: 'user', text, node: node?.id || null });
    await ask(text, true);
  }

  async function ask(text, retry, note = null) {
    const reply = { role: 'assistant', text: '', note, tools: [], proposals: [], error: null, cost: null };
    messages.push(reply);
    const msg = messages.at(-1); // the reactive proxy
    busy = true;
    controller = new AbortController();
    let expired = false;
    try {
      await api.assistantChat({ message: text, conversation, node: node?.id || null, language: i18n.lang },
        (ev) => {
          if (ev.type === 'conversation') {
            conversation = ev.id;
            model = ev.model;
          } else if (ev.type === 'text') msg.text += ev.text;
          else if (ev.type === 'tool') msg.tools.push(toolLabel(ev, nameOf));
          else if (ev.type === 'proposal') msg.proposals.push({ id: ev.id, changes: ev.changes, warnings: ev.warnings, names: ev.names });
          else if (ev.type === 'done') msg.cost = ev.usage?.cost_usd ?? null;
          else if (ev.type === 'error') {
            if (ev.reason === 'assistant_expired' && retry) expired = true;
            else msg.error = errorText(ev.reason, ev.params);
          }
        }, controller.signal);
    } catch (e) {
      if (e?.name === 'AbortError') msg.error = msg.text ? null : t('assistant.stopped');
      else msg.error = e instanceof ApiError && e.status === 401 ? t('assistant.login') : t('app.api_error');
    } finally {
      busy = false;
      controller = null;
    }
    if (expired) { // the server restarted: start over quietly, once
      messages.pop();
      conversation = null;
      await ask(text, false, t('assistant.restarted'));
    }
  }

  // a prompt from outside (the network review): stop any answer, then a new chat
  let lastPrompt = null;
  let pending = $state(null);
  $effect(() => {
    if (!prompt || prompt.n === lastPrompt) return;
    lastPrompt = prompt.n;
    pending = prompt.text;
    untrack(stop);
  });
  $effect(() => {
    if (!open || !pending || busy) return;
    const text = pending;
    pending = null;
    untrack(() => {
      messages = [];
      conversation = null;
      model = null;
      send(text);
    });
  });

  function stop() {
    controller?.abort();
  }

  function newChat() {
    stop();
    messages = [];
    conversation = null;
    model = null;
    field?.focus();
  }

  function onkeydown(e) {
    if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
      e.preventDefault();
      send();
    }
  }

  // Escape: the drawer (right) closes first when it is open, unless focus is in here
  function onwindowkey(e) {
    if (e.key !== 'Escape' || !open) return;
    const inside = panel?.contains(document.activeElement);
    if (inside || !drawerOpen) {
      e.stopImmediatePropagation();
      onclose?.();
    }
  }
  let panel = $state();

  const suggestions = $derived(node ? SUGGESTIONS.device : SUGGESTIONS.general);
</script>

<svelte:window onkeydowncapture={onwindowkey} />

<aside class="ai" class:open aria-hidden={!open} aria-label={t('assistant.title')} bind:this={panel}
  onpointerdowncapture={() => oninteract?.()}
  onkeydowncapture={() => oninteract?.()}>
  {#if open}
    <div class="top">
      {#if onback}
        <button class="back" type="button" onclick={onback}>← {backLabel || node?.name || ''}</button>
      {:else}
        <h2>✦ {t('assistant.title')}</h2>
      {/if}
      <span class="spacer"></span>
      {#if messages.length && !setup}
        <button class="icon" type="button" onclick={newChat} title={t('assistant.new_chat')}
          aria-label={t('assistant.new_chat')}>↺</button>
      {/if}
      <button class="close" type="button" onclick={onclose} aria-label={t('drawer.close')}>×</button>
    </div>
    {#if setup === 'login'}
      <div class="setup">
        <p>{t('assistant.setup_login')}</p>
        <button class="btn" type="button" onclick={onlogin}>{t('assistant.setup_login_btn')}</button>
      </div>
    {:else if setup}
      <div class="setup">
        <p class="lead">{t('assistant.setup_off')}</p>
        <p>{t('assistant.setup_intro')}</p>
        <ol>
          <li>{t('assistant.setup_step_key')}</li>
          <li>{t('assistant.setup_step_enable')}</li>
        </ol>
        <p class="note">{t('assistant.setup_note')}</p>
        <button class="btn" type="button" onclick={onsetup}>{t('assistant.setup_open')}</button>
      </div>
    {:else}
    {#if model}<div class="sub">{MODEL_NAMES[model] || model}</div>{/if}

    <div class="list" bind:this={list} aria-live="polite">
      {#if !messages.length}
        <p class="hint">{node ? t('assistant.intro_device', { name: node.name }) : t('assistant.intro')}</p>
        <div class="sugg">
          {#each suggestions as key (key)}
            <button class="chip" type="button" onclick={() => send(t(key, { name: node?.name || '' }))}>
              {t(key, { name: node?.name || '' })}</button>
          {/each}
        </div>
      {/if}
      {#each messages as m, i (i)}
        {#if m.role === 'user'}
          <div class="msg user">{m.text}</div>
        {:else}
          <div class="msg bot">
            {#if m.note}<div class="note">{m.note}</div>{/if}
            {#each m.tools || [] as tl, j (j)}<div class="tool">· {t(tl.key, tl.params)}</div>{/each}
            <!-- renderMarkdown escapes everything: only its own tags are HTML -->
            {#if m.text}<div class="md">{@html renderMarkdown(m.text)}</div>{/if}
            {#each m.proposals || [] as p (p.id)}
              <ProposalCard proposal={p} {conversation} onopen={onproposal} />
            {/each}
            {#if busy && i === messages.length - 1 && !m.text}
              <div class="thinking"><span></span><span></span><span></span> {t('assistant.thinking')}</div>
            {/if}
            {#if m.error}<div class="err" role="alert">{m.error}</div>{/if}
            {#if m.cost != null}<div class="cost" title={t('assistant.cost_hint')}>≈ {formatCost(m.cost)}</div>{/if}
          </div>
        {/if}
      {/each}
    </div>

    <form class="ask" onsubmit={(e) => { e.preventDefault(); send(); }}>
      {#if node}
        <div class="ctx">{t('assistant.about', { name: node.name })}
          <button type="button" onclick={onclearnode} aria-label={t('assistant.clear_context')}>×</button></div>
      {/if}
      <div class="row">
        <textarea bind:this={field} bind:value={input} {onkeydown} rows="2" maxlength="4000"
          placeholder={t('assistant.placeholder')}></textarea>
        {#if busy}
          <button class="btn secondary" type="button" onclick={stop}>{t('assistant.stop')}</button>
        {:else}
          <button class="btn" type="submit" disabled={!input.trim()}>{t('assistant.send')}</button>
        {/if}
      </div>
      <p class="privacy">{t('assistant.privacy')}</p>
    </form>
    {/if}
  {/if}
</aside>

<style>
  /* the mirror image of .drawer in Drawer.svelte */
  .ai {
    position: fixed; top: 0; left: 0; height: 100%; width: min(380px, 100%); background: var(--panel2);
    border-right: 1px solid var(--line); transform: translateX(-100%); transition: 0.22s; z-index: 50;
    box-shadow: 8px 0 30px rgba(0, 0, 0, 0.4); visibility: hidden;
    display: flex; flex-direction: column;
  }
  .ai.open { transform: translateX(0); visibility: visible; }
  .setup { padding: 14px 20px; font-size: 13.5px; line-height: 1.5; overflow: auto; }
  .setup p { margin: 0 0 10px; }
  .setup .lead { font-weight: 600; font-size: 14.5px; }
  .setup ol { margin: 0 0 10px; padding-left: 20px; }
  .setup li { margin-bottom: 6px; }
  .setup .note { color: var(--muted); font-size: 12.5px; }
  .top { display: flex; align-items: center; gap: 6px; padding: 14px 12px 0 20px; }
  h2 { font-size: 16px; margin: 0; }
  .spacer { flex: 1; }
  .close, .icon { cursor: pointer; color: var(--muted); border: 0; background: none; line-height: 1; }
  .close { font-size: 22px; padding: 4px 6px; }
  .icon { font-size: 17px; padding: 4px 6px; }
  .close:hover, .icon:hover { color: var(--text); }
  .back { border: 0; background: none; color: var(--accent); font: inherit; font-size: 14px; cursor: pointer; padding: 4px 0; }
  .sub { color: var(--muted); font-size: 11.5px; padding: 2px 20px 0; }

  .list { flex: 1; overflow: auto; padding: 14px 20px; display: flex; flex-direction: column; gap: 12px; }
  .hint { color: var(--muted); font-size: 12.5px; line-height: 1.5; margin: 0; }
  .sugg { display: flex; flex-direction: column; align-items: flex-start; gap: 6px; }
  .chip {
    border: 1px solid var(--line); background: var(--bg); color: var(--text); border-radius: 14px;
    padding: 5px 11px; font: inherit; font-size: 12.5px; cursor: pointer; text-align: left;
  }
  .chip:hover { border-color: var(--accent); }
  .msg { font-size: 13px; line-height: 1.5; overflow-wrap: anywhere; }
  .user {
    align-self: flex-end; max-width: 85%; background: rgba(74, 168, 255, 0.14); border: 1px solid rgba(74, 168, 255, 0.3);
    border-radius: 12px 12px 2px 12px; padding: 7px 11px; white-space: pre-wrap;
  }
  .bot { align-self: stretch; }
  .md :global(p) { margin: 0 0 8px; }
  .md :global(ul), .md :global(ol) { margin: 0 0 8px; padding-left: 20px; }
  .md :global(code) { font-family: ui-monospace, Menlo, monospace; font-size: 11.5px; background: var(--bg); padding: 1px 4px; border-radius: 4px; }
  .md :global(pre) { background: var(--bg); padding: 8px; border-radius: 6px; overflow: auto; margin: 0 0 8px; }
  .md :global(pre code) { padding: 0; }
  .tool, .note { color: var(--muted); font-size: 11.5px; }
  .err { color: var(--red); font-size: 12.5px; }
  .cost { color: var(--muted); font-size: 10.5px; margin-top: -4px; }
  .thinking { color: var(--muted); font-size: 12px; display: flex; align-items: center; gap: 3px; }
  .thinking span { width: 5px; height: 5px; border-radius: 50%; background: var(--muted); animation: blink 1.2s infinite; }
  .thinking span:nth-child(2) { animation-delay: 0.2s; }
  .thinking span:nth-child(3) { animation-delay: 0.4s; margin-right: 4px; }
  @keyframes blink { 0%, 80%, 100% { opacity: 0.25; } 40% { opacity: 1; } }

  .ask { border-top: 1px solid var(--line); padding: 10px 20px 12px; }
  .ctx {
    display: inline-flex; align-items: center; gap: 4px; font-size: 11.5px; color: var(--accent);
    border: 1px solid rgba(74, 168, 255, 0.35); border-radius: 12px; padding: 2px 4px 2px 9px; margin-bottom: 8px;
  }
  .ctx button { border: 0; background: none; color: var(--muted); cursor: pointer; font-size: 14px; line-height: 1; }
  .row { display: flex; gap: 8px; align-items: flex-end; }
  textarea {
    flex: 1; resize: none; background: var(--bg); color: var(--text); border: 1px solid var(--line); border-radius: 8px;
    padding: 7px 9px; font: inherit; font-size: 13px; max-height: 160px;
  }
  textarea:focus { outline: 2px solid var(--accent); outline-offset: 0; border-color: transparent; }
  .privacy { color: var(--muted); font-size: 10.5px; margin: 6px 0 0; line-height: 1.4; }

  /* phone: a full-screen sheet; the safe area keeps the input above the home bar */
  @media (max-width: 760px) {
    .ai { width: 100%; border-right: 0; }
    .top { padding: 10px 8px 0 16px; }
    .close { font-size: 28px; }
    .list { padding: 12px 16px; }
    .ask { padding: 8px 12px calc(10px + env(safe-area-inset-bottom)); }
    textarea { font-size: 16px; } /* iOS zooms into smaller inputs */
  }
</style>
