<script>
  // One location in Settings → Devices: a calm summary (devices by state, internet,
  // network, how LuNetka reaches it, ports, last check), quick actions, and its
  // device tree when opened (the `children` snippet, rendered by Settings).
  import { locale, t } from '../../lib/i18n.svelte.js';
  import { formatMbit, ago } from '../../lib/linkspeed.js';

  /** site; summary: lib/sites.js siteSummary; reach: siteReach() result;
   *  open; ontoggle; onfind; onadd; onsettings: open its location settings;
   *  disabled: an editor is open elsewhere; forced: opened by the search (no toggle) */
  let { site, summary, reach = null, open = false, forced = false, ontoggle, onfind, onadd, onsettings,
    disabled = false, children } = $props();

  const c = $derived(summary.count);
  const speed = $derived.by(() => {
    const i = summary.internet;
    if (!i) return '';
    if (i.down != null || i.up != null) {
      return [i.down != null ? `↓ ${formatMbit(i.down)}` : '', i.up != null ? `↑ ${formatMbit(i.up)}` : ''].filter(Boolean).join(' · ');
    }
    return i.capacity != null ? formatMbit(i.capacity) : '';
  });
  const checked = $derived(summary.lastCheck ? ago(summary.lastCheck, locale()) : '');
  const bodyId = $derived(`site-body-${site.id}`);
</script>

<section class="card" class:open class:tail={summary.tailnet} aria-labelledby="site-title-{site.id}">
  <div class="head">
    <button class="title" type="button" onclick={ontoggle} aria-expanded={open} aria-controls={bodyId} disabled={forced}>
      <span class="chev" aria-hidden="true">›</span>
      <h3 id="site-title-{site.id}">{site.name}</h3>
      <span class="count">{t('sites.devices', { count: c.total })}</span>
    </button>
    <div class="acts">
      <button class="btn secondary small" type="button" onclick={onfind} {disabled}>🔍 <span class="lbl">{t('sites.find_here')}</span></button>
      <button class="btn secondary small" type="button" onclick={onadd} {disabled}>+ <span class="lbl">{t('sites.add_here')}</span></button>
      <button class="btn secondary small icon" type="button" onclick={onsettings} title={t('sites.settings')}
        aria-label={t('sites.settings_of', { site: site.name })}>⚙</button>
    </div>
  </div>

  <div class="health" aria-label={t('sites.health')}>
    {#if c.online}<span class="st"><i class="dot online"></i>{t('sites.online', { count: c.online })}</span>{/if}
    {#if c.down}<span class="st down"><i class="dot down"></i>{t('sites.down', { count: c.down })}</span>{/if}
    {#if c.unknown}<span class="st"><i class="dot unknown"></i>{t('sites.unknown', { count: c.unknown })}</span>{/if}
    {#if c.absent}<span class="st"><i class="dot absent"></i>{t('sites.absent', { count: c.absent })}</span>{/if}
    {#if c.untracked}<span class="st muted">{t('sites.untracked', { count: c.untracked })}</span>{/if}
    {#if !c.total}<span class="st muted">{t('settings.site_empty')}</span>{/if}
  </div>

  <dl class="facts">
    {#if summary.internet && (summary.internet.isp || speed)}
      <div><dt>{t('sites.internet')}</dt><dd>{[summary.internet.isp, speed].filter(Boolean).join(' · ')}</dd></div>
    {/if}
    {#if summary.subnets.length}
      <div><dt>{t('sites.network')}</dt><dd class="mono">{summary.subnets.join(', ')}</dd></div>
    {/if}
    {#if reach}
      <div><dt>{t('sites.reach')}</dt><dd class="reach {reach}">{t(`sites.reach_${reach}`)}</dd></div>
    {/if}
    {#if summary.ports}
      <div><dt>{t('sites.ports')}</dt>
        <dd>{t('sites.ports_value', { used: summary.ports.used, total: summary.ports.total, free: summary.ports.total - summary.ports.used })}</dd></div>
    {/if}
    {#if checked}
      <div><dt>{t('sites.checked')}</dt><dd>{checked}</dd></div>
    {/if}
  </dl>

  {#if open}
    <div class="body" id={bodyId}>{@render children?.()}</div>
  {/if}
</section>

<style>
  .card {
    border: 1px solid var(--line); border-radius: 14px; background: rgba(255, 255, 255, 0.015);
    padding: 14px 16px 12px; transition: border-color 0.15s;
  }
  .card:hover { border-color: #36414f; }
  .card.open { border-color: #36414f; background: rgba(255, 255, 255, 0.025); }
  .card.tail { border-left: 3px solid var(--ts); }
  .head { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
  .title {
    flex: 1; min-width: 0; display: flex; align-items: baseline; gap: 10px; border: 0; background: none; color: inherit;
    font: inherit; padding: 2px 0; cursor: pointer; text-align: left; border-radius: 6px;
  }
  .title:disabled { cursor: default; }
  .title:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  .chev { color: var(--muted); display: inline-block; transition: transform 0.15s; font-size: 16px; width: 10px; }
  .open .chev { transform: rotate(90deg); }
  .title h3 { margin: 0; font-size: 15px; overflow-wrap: anywhere; }
  .count { color: var(--muted); font-size: 12.5px; white-space: nowrap; }
  .acts { display: flex; gap: 6px; }
  .icon { padding-left: 9px; padding-right: 9px; }
  .health { display: flex; flex-wrap: wrap; gap: 4px 14px; margin: 8px 0 0 20px; font-size: 12.5px; }
  .st { display: inline-flex; align-items: center; gap: 6px; }
  .st.down { color: var(--red); }
  .muted { color: var(--muted); }
  .dot { width: 7px; height: 7px; border-radius: 50%; display: inline-block; background: var(--grey); }
  .dot.online { background: var(--green); }
  .dot.down { background: var(--red); }
  .facts {
    display: flex; flex-wrap: wrap; gap: 6px 22px; margin: 10px 0 2px 20px; font-size: 12px;
  }
  .facts div { display: flex; flex-direction: column; gap: 1px; min-width: 0; }
  dt { color: var(--muted); font-size: 10.5px; text-transform: uppercase; letter-spacing: 0.4px; }
  dd { margin: 0; overflow-wrap: anywhere; }
  .mono { font-family: ui-monospace, Menlo, monospace; font-size: 11.5px; }
  .reach.unreachable, .reach.away { color: var(--amber); }
  .reach.tailnet { color: var(--ts); }
  .body { margin-top: 12px; border-top: 1px solid var(--line); padding-top: 4px; }

  @media (max-width: 760px) {
    .card { padding: 12px 12px 10px; }
    .acts { width: 100%; }
    .acts .btn { flex: 1; }
    .acts .icon { flex: 0 0 auto; }
    .health, .facts { margin-left: 0; }
    .facts { gap: 6px 16px; }
  }
</style>
