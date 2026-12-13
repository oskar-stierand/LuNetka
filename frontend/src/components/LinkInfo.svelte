<script>
  import { t, has, locale } from '../lib/i18n.svelte.js';
  import { speedMbit } from '../lib/flow.js';
  import { ago, formatMbit } from '../lib/linkspeed.js';
  import SpeedTest from './SpeedTest.svelte';

  /** The node's uplink: manual label, automatic values (status.link), and the
   *  speed test when this browser is that device (mine). */
  let { node, parent = null, link = null, mine = false, nameOf = (id) => id, ondone = null } = $props();

  const manual = $derived(speedMbit(node.link?.label));
  const reasonText = (code, params = {}) => (has(`reason.${code}`) ? t(`reason.${code}`, params) : code);
  const when = (at) => ago(at, locale());

  function negotiatedDetail(n) {
    const p = n.params || {};
    const bits = [t(`link.src_${n.source}`)];
    if (p.phy) bits.push(p.phy);
    if (p.rssi != null) bits.push(`${p.rssi} dBm`);
    if (n.source === 'upnp_wan' && p.up_mbit) bits.push(`↑ ${formatMbit(p.up_mbit)}`);
    return bits.join(' · ');
  }

  const show = $derived(!!(manual || link || mine));
</script>

{#if show}
  <section class="link">
    <h3>{parent ? t('link.title', { parent: parent.name }) : t('link.title_plain')}</h3>
    {#if manual}
      <div class="row"><span class="k">{t('link.manual')}</span>
        <span class="v"><b>{formatMbit(manual)}</b><small>{t('link.src_manual')}</small></span></div>
    {/if}
    {#if link?.negotiated}
      <div class="row"><span class="k">{t('link.negotiated')}</span>
        <span class="v"><b>{formatMbit(link.negotiated.mbit)}</b>
          <small>{negotiatedDetail(link.negotiated)} · {when(link.negotiated.at)}</small></span></div>
    {/if}
    {#if link?.measured}
      <div class="row"><span class="k">{t('link.measured_title')}</span>
        <span class="v"><b>↓ {formatMbit(link.measured.down_mbit) || '–'} · ↑ {formatMbit(link.measured.up_mbit) || '–'}</b>
          <small>{t('link.src_browser')} · {when(link.measured.at)}</small></span></div>
    {/if}
    {#if link?.estimate}
      <div class="row"><span class="k">{t('link.estimate_title')}</span>
        <span class="v">
          {#if link.estimate.mbit}<b>≈ {formatMbit(link.estimate.mbit)}</b>
          {:else}<span>{reasonText(link.estimate.reason)}</span>{/if}
          <small>{t('link.src_ping_slope')} · {when(link.estimate.at)}</small></span></div>
    {/if}
    {#if link?.traffic}
      <div class="row"><span class="k">{t('link.traffic')}</span>
        <span class="v"><b>↓ {formatMbit(link.traffic.rx_mbit) || '0'}/s · ↑ {formatMbit(link.traffic.tx_mbit) || '0'}/s</b>
          <small>{t('link.src_upnp')}</small></span></div>
    {/if}
    {#each link?.notes || [] as n, i (i)}
      <p class="note">{reasonText(n.reason, n.params)}</p>
    {/each}
    {#if mine}
      <div class="mine"><SpeedTest {nameOf} {ondone} /></div>
    {/if}
  </section>
{/if}

<style>
  .link { margin-top: 18px; }
  h3 { font-size: 12.5px; margin: 0 0 4px; color: var(--muted); font-weight: 600; text-transform: uppercase; letter-spacing: 0.4px; }
  .row { display: flex; justify-content: space-between; gap: 12px; padding: 8px 0; border-bottom: 1px solid var(--line); font-size: 12.5px; }
  .k { color: var(--muted); flex: none; }
  .v { text-align: right; display: flex; flex-direction: column; gap: 2px; }
  .v small { color: var(--muted); font-size: 11px; }
  .note { color: var(--muted); font-size: 11.5px; margin: 8px 0 0; line-height: 1.4; }
  .mine { margin-top: 12px; }
</style>
