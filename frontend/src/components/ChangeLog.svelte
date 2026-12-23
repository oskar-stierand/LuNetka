<script>
  // The network change log (the bell in the header; backend/netlog.py). App owns the
  // entries (it keeps them live with every status refresh) and the read mark; this
  // only shows them: filters by kind and site, day headings, relative times, a
  // flapping device folded into one row, and links to the devices.
  // mode 'panel': the RIGHT side panel, sharing that side with the device drawer
  // (a device opens its drawer, whose "← Change log" comes back here); full screen
  // on a phone. mode 'page': the whole log as its own page (#/log), e.g. for a
  // monitoring screen.
  import { untrack } from 'svelte';
  import { locale, t } from '../lib/i18n.svelte.js';
  import { badge, dayGroups, duration, entryText, filterEntries, foldFlaps, GROUPS, groupOf, iconOf, relTime } from '../lib/netlog.js';
  import AbsenceActions from './AbsenceActions.svelte';
  import { pendingAbsence } from '../lib/absence.js';
  import { pendingOffer } from '../lib/address.js';
  import { repeatOf } from '../lib/summary.js';

  /** entries: newest first; seenBefore: the read mark when the log was opened (newer
   *  entries are highlighted); unread: the bell's count; exists(id): the device is still
   *  in the config (its row is a link); onselect(id): open its drawer; repeats: {id: outages}
   *  of devices with repeated outages (backend/outages.py), marked on their down entries;
   *  onsummary(id): open a weekly summary; onclients(): open the device search at the
   *  client lists (a new device in the network) */
  let { mode = 'panel', open = true, entries = [], more = false, loading = false, error = false, unread = 0,
    seenBefore = null, sites = [], nameOf = (id) => id, exists = () => false, onselect, onmarkread, onloadmore,
    onclose, onpage = null, onretry = null, repeats = {}, onsummary = null, onclients = null,
    status = {}, onaddress = null, onabsence = null } = $props();
  // status + onaddress(id, body): a found new address can be answered right in its entry
  let answering = $state(null); // entry id
  let answerError = $state(null); // {id, key}
  async function answer(e, action, address) {
    answering = e.id;
    answerError = null;
    try {
      await onaddress(e.node, { action, address });
    } catch (err) {
      answerError = { id: e.id, key: err?.key || 'address.failed' };
    } finally {
      answering = null;
    }
  }

  const page = $derived(mode === 'page');
  const shown = $derived(page || open);

  // filters (this tab only)
  let groups = $state(new Set(Object.keys(GROUPS)));
  let site = $state('');
  // with everything shown, a click shows only that kind; then each click adds or removes one
  function toggle(g) {
    const all = groups.size === Object.keys(GROUPS).length;
    const next = all ? new Set([g]) : new Set(groups);
    if (!all && next.has(g)) next.delete(g);
    else next.add(g);
    groups = next.size ? next : new Set(Object.keys(GROUPS)); // never filter everything away
  }

  // relative times move on by themselves
  let now = $state(Date.now() / 1000);
  $effect(() => {
    if (!shown) return;
    untrack(() => (now = Date.now() / 1000));
    const timer = setInterval(() => (now = Date.now() / 1000), 30_000);
    return () => clearInterval(timer);
  });

  const visible = $derived(filterEntries(entries, { groups, site: site || null }));
  const days = $derived(dayGroups(visible, now).map((d) => ({ ...d, rows: foldFlaps(d.entries) })));
  const siteName = (id) => sites.find((s) => s.id === id)?.name || id;
  const multiSite = $derived(sites.length > 1);

  function dayTitle(d) {
    if (d.rel) return t(`log.${d.rel}`);
    return new Date(d.ts * 1000).toLocaleDateString(locale(), { weekday: 'long', day: 'numeric', month: 'long' });
  }
  const clock = (ts) => new Date(ts * 1000).toLocaleTimeString(locale(), { hour: '2-digit', minute: '2-digit' });
  const full = (ts) => new Date(ts * 1000).toLocaleString(locale());
  function when(ts) {
    const r = relTime(ts, now);
    return r.key === 'time' ? clock(ts) : t(`log.ago_${r.key}`, { n: r.n });
  }
  function text(e) {
    const { key, params } = entryText(e, { t, locale: locale(), nameOf });
    return t(key, params);
  }
  const isNew = (id) => seenBefore != null && id > seenBefore;
  const tone = (kind) => (['down', 'integration_down', 'ports_opened'].includes(kind) ? 'bad'
    : kind === 'up' || kind === 'integration_up' ? 'good' : kind === 'reboot' || kind === 'unwatched' || kind === 'address_found' || groupOf(kind) === 'clients' ? 'warn' : 'info');
  const repeat = (e) => repeatOf(e, repeats, now);

  // Escape closes the panel (the drawer, when open, hides it and handles Escape itself)
  let root = $state();
  function onwindowkey(e) {
    if (e.key !== 'Escape' || page || !open) return;
    e.stopImmediatePropagation();
    onclose?.();
  }
</script>

<svelte:window onkeydowncapture={onwindowkey} />

{#snippet meta(e)}
  <span class="meta">
    <time datetime={new Date(e.ts * 1000).toISOString()} title={full(e.ts)}>{when(e.ts)}</time>
    {#if multiSite && e.site}<span>· {siteName(e.site)}</span>{/if}
    {#if e.source}<span>· {t('log.via', { source: t(`log.source.${e.source}`) })}</span>{/if}
  </span>
{/snippet}

{#snippet rep(e)}
  {#if repeat(e)}<span class="repeat" title={t('log.repeats_hint')}>{t('log.repeats', { count: repeat(e) })}</span>{/if}
{/snippet}

{#snippet row(e)}
  {#if e.kind === 'weekly_summary' && onsummary && e.params?.id}
    <button class="item info" class:new={isNew(e.id)} type="button" onclick={() => onsummary(e.params.id)}>
      <span class="ic" aria-hidden="true">{iconOf(e.kind)}</span>
      <span class="tx"><span class="msg">{text(e)}</span>{@render meta(e)}</span>
      <span class="go" aria-hidden="true">›</span>
    </button>
  {:else if groupOf(e.kind) === 'clients' && onclients}
    <button class="item warn" class:new={isNew(e.id)} type="button" onclick={onclients} title={t('log.open_clients')}>
      <span class="ic" aria-hidden="true">{iconOf(e.kind)}</span>
      <span class="tx"><span class="msg">{text(e)}</span>{@render meta(e)}</span>
      <span class="go" aria-hidden="true">›</span>
    </button>
  {:else if e.node && exists(e.node)}
    <button class="item {tone(e.kind)}" class:new={isNew(e.id)} type="button" onclick={() => onselect?.(e.node)}>
      <span class="ic" aria-hidden="true">{iconOf(e.kind)}</span>
      <span class="tx"><span class="msg">{text(e)}{@render rep(e)}</span>{@render meta(e)}</span>
      <span class="go" aria-hidden="true">›</span>
    </button>
    {@const offer = onaddress ? pendingOffer(e, status) : null}
    {#if offer}
      <div class="acts">
        <button class="btn small" type="button" disabled={answering === e.id} onclick={() => answer(e, 'accept', offer)}>{t('address.update')}</button>
        <button class="btn secondary small" type="button" disabled={answering === e.id} onclick={() => answer(e, 'dismiss', offer)}>{t('address.dismiss')}</button>
      </div>
    {/if}
    {#if onabsence && pendingAbsence(e, status)}
      <div class="absence"><AbsenceActions nodeId={e.node} onanswer={onabsence} /></div>
    {/if}
    {#if answerError?.id === e.id}<p class="err" role="alert">{t(answerError.key)}</p>{/if}
  {:else}
    <div class="item {tone(e.kind)}" class:new={isNew(e.id)}>
      <span class="ic" aria-hidden="true">{iconOf(e.kind)}</span>
      <span class="tx"><span class="msg">{text(e)}</span>{@render meta(e)}</span>
    </div>
  {/if}
{/snippet}

<svelte:element this={page ? 'main' : 'aside'} class={page ? 'logpage' : 'log'} class:open={shown}
  aria-hidden={!shown} aria-labelledby="log-title" bind:this={root}>
  {#if shown}
    <div class="top">
      <h2 id="log-title">🔔 {t('log.title')}</h2>
      {#if unread}<span class="count">{t('log.unread', { count: badge(unread) })}</span>{/if}
      <span class="spacer"></span>
      {#if unread}
        <button class="linkbtn" type="button" onclick={onmarkread}>✓ {t('log.mark_read')}</button>
      {/if}
      {#if onpage}
        <button class="icon" type="button" onclick={onpage} title={t('log.fullscreen')} aria-label={t('log.fullscreen')}>⤢</button>
      {/if}
      {#if page}
        <button class="btn secondary small" type="button" onclick={onclose}>← {t('log.back_map')}</button>
      {:else}
        <button class="close" type="button" onclick={onclose} aria-label={t('drawer.close')}>×</button>
      {/if}
    </div>
    <div class="filters" role="group" aria-label={t('log.filter')}>
      {#each Object.keys(GROUPS) as g (g)}
        <button class="chip" type="button" aria-pressed={groups.has(g)} onclick={() => toggle(g)}>{t(`log.group.${g}`)}</button>
      {/each}
      {#if multiSite}
        <select bind:value={site} aria-label={t('log.site')}>
          <option value="">{t('log.all_sites')}</option>
          {#each sites as s (s.id)}<option value={s.id}>{s.name}</option>{/each}
        </select>
      {/if}
    </div>
    <div class="body">
      {#if error}
        <p class="err" role="alert">{t('log.error')}
          {#if onretry}<button class="linkbtn" type="button" onclick={onretry}>{t('app.retry')}</button>{/if}</p>
      {/if}
      {#if !entries.length && !loading && !error}
        <p class="empty">{t('log.empty')}</p>
      {:else if !visible.length && !loading && !error}
        <p class="empty">{t('log.empty_filtered')}</p>
      {/if}
      {#each days as d (d.day)}
        <h4>{dayTitle(d)}</h4>
        <ul>
          {#each d.rows as r (r.type === 'flaps' ? `f-${r.node}-${r.id}` : r.entry.id)}
            <li>
              {#if r.type === 'flaps'}
                <details class="flaps" class:new={isNew(r.id)}>
                  <summary>
                    <span class="ic bad" aria-hidden="true">≋</span>
                    <span class="tx">
                      <span class="msg">{t('log.flaps', { name: r.name, count: r.count })}{#if r.downtime_s}{' '}<small>· {t('log.flaps_total', { duration: duration(r.downtime_s, locale()) })}</small>{/if}{@render rep(r.entries.find((x) => x.kind === 'down'))}</span>
                      <span class="meta"><time title={full(r.ts)}>{when(r.ts)}</time>
                        {#if multiSite && r.site}<span>· {siteName(r.site)}</span>{/if}</span>
                    </span>
                  </summary>
                  {#if exists(r.node)}
                    <button class="linkbtn open" type="button" onclick={() => onselect?.(r.node)}>{t('log.open_device', { name: nameOf(r.node) })} ›</button>
                  {/if}
                  <ul class="sub">
                    {#each r.entries as e (e.id)}
                      <li class={tone(e.kind)}><span class="ic" aria-hidden="true">{iconOf(e.kind)}</span>
                        <span>{clock(e.ts)}</span> <span class="msg">{text(e)}</span></li>
                    {/each}
                  </ul>
                </details>
              {:else}
                {@render row(r.entry)}
              {/if}
            </li>
          {/each}
        </ul>
      {/each}
      {#if loading}<p class="empty">{t('app.loading')}</p>{/if}
      {#if more && !loading}
        <button class="btn secondary small older" type="button" onclick={onloadmore}>{t('log.load_more')}</button>
      {/if}
    </div>
  {/if}
</svelte:element>

<style>
  .absence { padding: 0 10px 8px 34px; }
  .acts { display: flex; gap: 8px; flex-wrap: wrap; padding: 2px 10px 8px 34px; }
  /* the right side panel: the device drawer's place and look (Drawer.svelte) */
  .log {
    position: fixed; top: 0; right: 0; height: 100%; width: min(380px, 100%); background: var(--panel2);
    border-left: 1px solid var(--line); transform: translateX(100%); transition: 0.22s; z-index: 50;
    box-shadow: -8px 0 30px rgba(0, 0, 0, 0.4); visibility: hidden; display: flex; flex-direction: column;
  }
  .log.open { transform: translateX(0); visibility: visible; }
  /* the page: the same content, wide and centred */
  .logpage { max-width: 860px; margin: 0 auto; padding: 8px 20px 40px; display: flex; flex-direction: column; }
  .logpage .top { padding: 14px 0 0; }
  .logpage .filters, .logpage .body { padding-left: 0; padding-right: 0; }
  .logpage .msg { font-size: 14px; }
  .top { display: flex; align-items: center; gap: 6px; padding: 14px 12px 0 20px; flex-wrap: wrap; }
  h2 { font-size: 16px; margin: 0; }
  .count { color: var(--accent); font-size: 12px; }
  .spacer { flex: 1; }
  .icon, .close { border: 0; background: none; color: var(--muted); cursor: pointer; line-height: 1; padding: 4px 6px; }
  .icon { font-size: 17px; }
  .close { font-size: 22px; }
  .icon:hover, .close:hover { color: var(--text); }
  .linkbtn { border: 0; background: none; color: var(--accent); cursor: pointer; font: inherit; font-size: 12px; padding: 2px 4px; }
  .linkbtn:hover { text-decoration: underline; }
  .filters { display: flex; flex-wrap: wrap; gap: 6px; padding: 10px 20px 4px; align-items: center; }
  .chip {
    border: 1px solid var(--line); background: var(--bg); color: var(--muted); border-radius: 12px;
    padding: 2px 10px; font: inherit; font-size: 12px; cursor: pointer;
  }
  .chip[aria-pressed='true'] { color: var(--text); border-color: var(--accent); background: color-mix(in srgb, var(--accent) 14%, transparent); }
  select {
    background: var(--bg); color: var(--text); border: 1px solid var(--line); border-radius: 12px;
    padding: 2px 8px; font: inherit; font-size: 12px; margin-left: auto;
  }
  .body { flex: 1; overflow: auto; padding: 0 20px 20px; }
  h4 { font-size: 11.5px; margin: 14px 0 6px; color: var(--muted); text-transform: uppercase; letter-spacing: 0.4px; }
  ul { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 4px; }
  .item, .flaps {
    display: flex; gap: 10px; align-items: flex-start; width: 100%; text-align: left; font: inherit; color: var(--text);
    background: var(--bg); border: 1px solid var(--line); border-radius: 8px; padding: 7px 10px;
  }
  .flaps { display: block; }
  button.item { cursor: pointer; }
  button.item:hover { border-color: var(--accent); }
  .new { border-left: 3px solid var(--accent); }
  .ic { flex: none; width: 16px; text-align: center; font-size: 12px; line-height: 19px; color: var(--blue); }
  .bad .ic, .ic.bad { color: var(--red); }
  .good .ic { color: var(--green); }
  .warn .ic { color: var(--amber); }
  .tx { display: flex; flex-direction: column; gap: 1px; min-width: 0; flex: 1; }
  .msg { font-size: 13px; line-height: 1.45; overflow-wrap: anywhere; }
  .msg small { color: var(--muted); font-size: 12px; }
  .meta { color: var(--muted); font-size: 11.5px; display: flex; flex-wrap: wrap; gap: 0 4px; }
  .go { color: var(--muted); align-self: center; }
  summary { display: flex; gap: 10px; align-items: flex-start; cursor: pointer; list-style: none; }
  summary::-webkit-details-marker { display: none; }
  .open { margin: 6px 0 0 22px; }
  .sub { margin: 6px 0 2px 22px; gap: 2px; font-size: 12px; color: var(--muted); }
  .sub li { display: flex; gap: 6px; align-items: baseline; }
  .sub .msg { font-size: 12px; color: var(--text); }
  .err { color: var(--red); font-size: 13px; }
  .empty { color: var(--muted); font-size: 12.5px; margin: 14px 0; line-height: 1.5; }
  .older { margin-top: 14px; width: 100%; }

  @media (max-width: 760px) {
    .log { width: 100%; border-left: 0; }
    .top { padding: 10px 8px 0 16px; }
    .filters { padding: 10px 16px 4px; }
    .body { padding: 0 16px calc(16px + env(safe-area-inset-bottom)); }
    .close { font-size: 28px; }
    .logpage { padding: 4px 14px 32px; }
  }
  .repeat { margin-left: 6px; font-size: 11px; padding: 1px 6px; border-radius: 8px; white-space: nowrap;
    background: rgba(210, 153, 34, 0.15); color: var(--amber); }
</style>
