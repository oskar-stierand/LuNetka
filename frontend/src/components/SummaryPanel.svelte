<script>
  // The weekly summary (phase 6; backend/weekly.py). LuNetka's rules compute the
  // facts; the AI (Claude Haiku 5.5, when the assistant is on) only turns them into
  // a short text. Without the AI the facts are the whole summary. A side panel on
  // the LEFT, in the assistant's / review's place (App keeps one of them there);
  // full screen on a phone. #/summary opens it; #/summary/<id> a given one.
  import { untrack } from 'svelte';
  import { api, ApiError } from '../lib/api.js';
  import { renderMarkdown } from '../lib/assistant.js';
  import { locale, t } from '../lib/i18n.svelte.js';
  import { findingDevices, findingKey, findingParams } from '../lib/review.js';
  import { aiNote, dur, pct, rangeLabel, sections, tiles } from '../lib/summary.js';

  /** pick: a summary id to show (else the newest); demo: fictional data, nothing to make;
   *  onselect(id): a device's drawer; onexplain: open the assistant about the repeated
   *  outages, or null (no AI); onsetup: Settings → Integrations; onclose */
  let { open = false, pick = null, demo = false, nameOf = (id) => id, siteName = (id) => id, onselect,
    onexplain = null, onsetup = null, onclose, drawerOpen = false } = $props();

  let list = $state(null); // [{id, kind, created, start, end, has_text, availability, outages}]
  let ai = $state(null); // {ready, model, tz}
  let current = $state(null); // the summary shown
  let chosen = $state(null);
  let error = $state(null);
  let busy = $state(null); // 'make' | 'text' | null
  let failed = $state(null); // a failed action's message

  const lang = () => locale().split('-')[0];
  const errText = (e) => (e instanceof ApiError && e.status === 401 ? t('assistant.login') : t('summary.error'));

  async function loadList(prefer = null) {
    error = null;
    try {
      const res = await api.summaries(lang());
      list = res.summaries;
      ai = res.ai;
      const id = prefer && list.some((s) => s.id === prefer) ? prefer : list[0]?.id ?? null;
      await show(id);
    } catch (e) {
      error = errText(e);
    }
  }

  async function show(id) {
    chosen = id;
    failed = null;
    error = '';
    if (!id) return (current = null);
    try {
      const res = await api.summary(id, lang());
      if (chosen === id) current = res; // a slower reply must not replace a newer choice
    } catch (e) {
      if (chosen === id) error = errText(e);
    }
  }

  async function make() {
    busy = 'make';
    failed = null;
    try {
      const s = await api.makeSummary();
      await loadList(s.id);
    } catch (e) {
      failed = errText(e);
    } finally {
      busy = null;
    }
  }

  async function write() {
    busy = 'text';
    failed = null;
    try {
      current = await api.summaryText(current.id, lang());
      list = list.map((s) => (s.id === current.id ? { ...s, has_text: !!current.text } : s));
    } catch (e) {
      failed = errText(e);
    } finally {
      busy = null;
    }
  }

  // a fresh list every time the panel opens (or another summary is asked for)
  $effect(() => {
    if (open) {
      const p = pick;
      untrack(() => loadList(p));
    }
  });

  let panel = $state();
  function onwindowkey(e) {
    if (e.key !== 'Escape' || !open) return;
    if (panel?.contains(document.activeElement) || !drawerOpen) {
      e.stopImmediatePropagation();
      onclose?.();
    }
  }

  const facts = $derived(current?.facts);
  const sec = $derived(sections(facts));
  const note = $derived(aiNote(current));
  const names = (id) => facts?.names?.[id] || nameOf(id);
  const ctx = $derived({ nameOf: names, siteName, t, num: (n) => n.toLocaleString(locale()), locale: locale() });
  const money = (v) => new Intl.NumberFormat(locale(), { style: 'currency', currency: 'USD',
    maximumSignificantDigits: 2 }).format(v);
  const kindLabel = (s) => t(s.kind === 'weekly' ? 'summary.kind_weekly' : 'summary.kind_manual');
  const TREND = { better: '▲', worse: '▼', same: '=' };
</script>

<svelte:window onkeydowncapture={onwindowkey} />

{#snippet dev(id)}
  {#if facts?.names?.[id] && nameOf(id) !== id}
    <button class="dev" type="button" onclick={() => onselect?.(id)}>{names(id)}</button>
  {:else}
    <span class="dev gone">{names(id)}</span>
  {/if}
{/snippet}

<aside class="summary" class:open aria-hidden={!open} aria-labelledby="summary-title" bind:this={panel}>
  {#if open}
  <div class="top">
    <h2 id="summary-title">▤ {t('summary.title')}</h2>
    <span class="spacer"></span>
    <button class="close" type="button" onclick={onclose} aria-label={t('drawer.close')}>×</button>
  </div>
  <div class="body">
    {#if error}
      <p class="err" role="alert">{error}</p>
    {:else if !list}
      <p class="lead">{t('app.loading')}</p>
    {:else}
      <div class="bar">
        {#if list.length}
          <select class="input" value={chosen} onchange={(e) => show(e.currentTarget.value)} aria-label={t('summary.pick')}>
            {#each list as s (s.id)}
              <option value={s.id}>{rangeLabel(s.start, s.end, locale())} · {kindLabel(s)}</option>
            {/each}
          </select>
        {/if}
        {#if !demo}
          <button class="btn small secondary" type="button" onclick={make} disabled={!!busy}>
            {busy === 'make' ? t('summary.making') : t('summary.make')}</button>
        {/if}
      </div>
      <p class="lead">{demo ? t('summary.demo') : t('summary.schedule', { tz: current?.tz || ai?.tz || '' })}</p>
      {#if failed}<p class="err" role="alert">{failed}</p>{/if}

      {#if !current}
        <div class="empty"><b>{t('summary.empty_title')}</b><p>{t('summary.empty')}</p></div>
      {:else}
        <h3>{rangeLabel(current.start, current.end, locale())}</h3>

        <!-- the AI's words (or why there are none) -->
        <section class="ai">
          {#if current.text}
            <div class="md">{@html renderMarkdown(current.text.content)}</div>
          {/if}
          <p class="note">
            {#if note.kind === 'demo'}✦ {t('summary.ai_demo')}
            {:else if note.kind === 'written'}✦ {t('summary.ai_written', { model: 'Claude Haiku 5.5' })}{#if note.cost != null}{' · '}{t('summary.ai_cost', { cost: money(note.cost) })}{/if}
            {:else if note.kind === 'off'}{t('summary.ai_off')}
            {:else if note.kind === 'error'}{t('summary.ai_failed', { reason: t(`reason.${note.reason}`, note.params) })}
            {/if}
          </p>
          {#if !demo && ai?.ready && !busy}
            <button class="btn small" type="button" onclick={write}>✦ {current.text ? t('summary.rewrite') : t('summary.write')}</button>
          {:else if busy === 'text'}
            <p class="note">{t('summary.writing')}</p>
          {:else if !demo && !ai?.ready && onsetup}
            <button class="linkbtn" type="button" onclick={onsetup}>{t('summary.ai_setup')}</button>
          {/if}
        </section>

        {#if facts && !facts.has_data}
          <p class="lead">{t('summary.no_data')}</p>
        {/if}

        <!-- the facts -->
        <div class="tiles">
          {#each tiles(facts, locale()) as tile (tile.key)}
            <div class="tile">
              <span class="k">{t(`summary.tile.${tile.key}`)}</span>
              <b>{tile.value}</b>
              {#if tile.prev != null}
                <span class="prev {tile.trend.dir}">{#if tile.trend.dir}<span aria-hidden="true">{TREND[tile.trend.dir]}</span>{/if}
                  {t('summary.prev', { value: tile.prev })}</span>
              {/if}
            </div>
          {/each}
        </div>
        {#if facts?.totals?.longest}
          <p class="small">{t('summary.longest', { name: names(facts.totals.longest.id),
            duration: dur(facts.totals.longest.duration_s, locale()) })}</p>
        {/if}

        {#if sec.repeated}
          <h4>{t('summary.repeated')}</h4>
          <ul class="cards">
            {#each facts.repeated as f, i (i)}
              <li class={f.severity}>
                <p>{t(findingKey(f), findingParams(f, ctx))}</p>
                <div class="devs">{#each findingDevices(f) as id (id)}{@render dev(id)}{/each}</div>
              </li>
            {/each}
          </ul>
          {#if onexplain}
            <button class="btn small secondary" type="button" onclick={onexplain}>✦ {t('outages.explain')}</button>
          {/if}
        {/if}

        {#if sec.most}
          <h4>{t('summary.most')}</h4>
          <ul class="rows">
            {#each facts.most_outages as d (d.id)}
              <li>{@render dev(d.id)}
                <span>{t('summary.outages_n', { count: d.own })}{#if d.down_s}{' · '}{dur(d.down_s, locale())}{/if}</span>
                <span class="muted">{pct(d.availability, locale())}</span></li>
            {/each}
          </ul>
        {/if}

        {#if sec.sites}
          <h4>{t('summary.sites')}</h4>
          <ul class="rows">
            {#each facts.sites as s (s.id)}
              <li><b>{facts.site_names?.[s.id] || siteName(s.id)}</b>
                <span>{pct(s.availability, locale())}</span>
                <span class="muted">{t('summary.outages_n', { count: s.outages })}</span></li>
            {/each}
          </ul>
        {/if}

        {#if sec.reboots}
          <h4>{t('summary.reboots')}</h4>
          <ul class="rows">
            {#each facts.reboots as r (r.id)}<li>{@render dev(r.id)}<span>{r.reboots}×</span></li>{/each}
          </ul>
        {/if}

        {#if sec.devices}
          <h4>{t('summary.devices')}</h4>
          <ul class="rows">
            {#each facts.added as d, i (i)}<li><span class="plus">+</span>{@render dev(d.id)}
              <span class="muted">{t(`node_type.${d.type}`)}</span></li>{/each}
            {#each facts.removed as d, i (i)}<li><span class="warn">−</span><span class="dev gone">{names(d.id)}</span>
              <span class="muted">{t(`node_type.${d.type}`)}</span></li>{/each}
          </ul>
        {/if}

        {#if sec.ports}
          <h4>{t('summary.ports')}</h4>
          <ul class="rows">
            {#each facts.ports_opened as p, i (i)}<li><span class="warn">⊕</span>{@render dev(p.id)}
              <span>{t('summary.ports_opened', { ports: (p.ports || []).join(', ') })}</span></li>{/each}
            {#each facts.ports_closed as p, i (i)}<li><span class="muted">⊖</span>{@render dev(p.id)}
              <span>{t('summary.ports_closed', { ports: (p.ports || []).join(', ') })}</span></li>{/each}
          </ul>
        {/if}

        {#if sec.latency}
          <h4>{t('summary.latency')}</h4>
          <ul class="rows">
            {#each facts.latency as l (l.id)}<li>{@render dev(l.id)}
              <span>{t('summary.latency_change', { from: l.prev_avg_ms, to: l.avg_ms })}</span></li>{/each}
          </ul>
        {/if}

        {#if facts?.totals?.config_changes}
          <p class="small">{t('summary.config', { count: facts.totals.config_changes })}</p>
        {/if}
        <p class="privacy">{t('summary.privacy')}</p>
      {/if}
    {/if}
  </div>
  {/if}
</aside>

<style>
  /* the same side panel as the review (ReviewPanel.svelte), in its place on the left */
  .summary {
    position: fixed; top: 0; left: 0; height: 100%; width: min(420px, 100%); background: var(--panel2);
    border-right: 1px solid var(--line); transform: translateX(-100%); transition: 0.22s; z-index: 50;
    box-shadow: 8px 0 30px rgba(0, 0, 0, 0.4); visibility: hidden; display: flex; flex-direction: column;
  }
  .summary.open { transform: translateX(0); visibility: visible; }
  .top { display: flex; align-items: center; gap: 4px; padding: 14px 12px 0 20px; }
  h2 { font-size: 16px; margin: 0; }
  h3 { font-size: 14px; margin: 12px 0 8px; }
  h4 { font-size: 12px; margin: 16px 0 6px; text-transform: uppercase; letter-spacing: 0.4px; color: var(--muted); }
  .body { flex: 1; overflow: auto; padding: 8px 20px 24px; }
  .spacer { flex: 1; }
  .close { border: 0; background: none; color: var(--muted); cursor: pointer; line-height: 1; padding: 4px 6px; font-size: 22px; }
  .close:hover { color: var(--text); }
  .bar { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
  .bar select { flex: 1; min-width: 0; }
  .lead { color: var(--muted); font-size: 12.5px; margin: 8px 0; line-height: 1.5; }
  .small { font-size: 12.5px; margin: 6px 0; color: var(--muted); }
  .err { color: var(--red); font-size: 13px; }
  .ai { background: var(--bg); border: 1px solid var(--line); border-left: 3px solid var(--accent); border-radius: 8px;
    padding: 10px 14px; margin-bottom: 12px; }
  .md { font-size: 13.5px; line-height: 1.55; }
  .md :global(p) { margin: 0 0 8px; }
  .md :global(ul) { margin: 0 0 8px; padding-left: 18px; }
  .md :global(li) { margin: 3px 0; }
  .note { color: var(--muted); font-size: 11.5px; margin: 4px 0 6px; }
  .linkbtn { border: 0; background: none; color: var(--accent); cursor: pointer; padding: 0; font: inherit; font-size: 12.5px; }
  .tiles { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
  .tile { background: var(--bg); border: 1px solid var(--line); border-radius: 8px; padding: 8px 10px; display: flex; flex-direction: column; gap: 2px; }
  .tile .k { color: var(--muted); font-size: 11.5px; }
  .tile b { font-size: 17px; }
  .prev { color: var(--muted); font-size: 11.5px; }
  .prev.better { color: var(--green); } .prev.worse { color: var(--amber); }
  ul { list-style: none; margin: 0; padding: 0; }
  .cards { display: flex; flex-direction: column; gap: 8px; margin-bottom: 8px; }
  .cards li { background: var(--bg); border: 1px solid var(--line); border-left: 3px solid var(--blue); border-radius: 8px; padding: 8px 12px; }
  .cards li.warning { border-left-color: var(--amber); } .cards li.problem { border-left-color: var(--red); }
  .cards p { margin: 0; font-size: 13px; line-height: 1.5; }
  .devs { display: flex; flex-wrap: wrap; gap: 5px; margin-top: 6px; }
  .rows li { display: flex; align-items: center; gap: 8px; font-size: 13px; padding: 4px 0; border-bottom: 1px solid var(--line); flex-wrap: wrap; }
  .rows li > span:last-child { margin-left: auto; }
  .muted { color: var(--muted); }
  .plus { color: var(--green); font-weight: 700; } .warn { color: var(--amber); font-weight: 700; }
  .dev {
    border: 1px solid var(--line); background: var(--panel2); color: var(--accent); border-radius: 12px;
    padding: 2px 9px; font: inherit; font-size: 12px; cursor: pointer;
  }
  button.dev:hover { border-color: var(--accent); }
  .dev.gone { color: var(--muted); cursor: default; }
  .empty b { font-size: 13.5px; }
  .empty p { margin: 2px 0 0; color: var(--muted); font-size: 12.5px; }
  .privacy { color: var(--muted); font-size: 11.5px; margin-top: 18px; line-height: 1.5; }

  @media (max-width: 760px) {
    .summary { width: 100%; border-right: 0; }
    .top { padding: 10px 8px 0 16px; }
    .body { padding: 8px 16px calc(16px + env(safe-area-inset-bottom)); }
    .close { font-size: 28px; }
  }
</style>
