<script>
  import { api } from '../lib/api.js';
  import { t, has, locale } from '../lib/i18n.svelte.js';
  import { speedMbit } from '../lib/flow.js';
  import { ago, formatMbit } from '../lib/linkspeed.js';
  import SpeedTest from './SpeedTest.svelte';

  /** The node's uplink: manual label, automatic values (status.link), the
   *  browser speed test when this browser is that device (mine), and an iperf3
   *  run for logged-in users when the device runs an iperf3 server. */
  let { node, parent = null, link = null, mine = false, canEdit = false, nameOf = (id) => id, ondone = null } = $props();

  const manual = $derived(speedMbit(node.link?.label));
  const reasonText = (code, params = {}) => (has(`reason.${code}`) ? t(`reason.${code}`, params) : code);
  const when = (at) => ago(at, locale());
  const negotiated = $derived(link?.negotiated_all || (link?.negotiated ? [link.negotiated] : []));
  const measured = $derived(link?.measured_all || (link?.measured ? [link.measured] : []));

  function detail(v) {
    const p = v.params || {};
    const bits = [t(`link.src_${v.source}`)];
    if (p.switch) bits.push(`${p.switch} · ${p.port}`);
    if (p.iface && v.source === 'truenas') bits.push(p.iface);
    if (p.phy) bits.push(p.phy);
    if (p.rssi != null) bits.push(`${p.rssi} dBm`);
    if (v.source === 'upnp_wan' && p.up_mbit) bits.push(`↑ ${formatMbit(p.up_mbit)}`);
    return bits.join(' · ');
  }

  let iperfBusy = $state(false);
  let iperfMsg = $state('');
  async function runIperf() {
    iperfBusy = true;
    iperfMsg = '';
    try {
      const res = await api.iperf3(node.id);
      if (res.reason) iperfMsg = reasonText(res.reason, res.params);
      else ondone?.(res);
    } catch (e) {
      iperfMsg = e.body?.reason ? reasonText(e.body.reason, e.body.params) : t('app.api_error');
    } finally {
      iperfBusy = false;
    }
  }

  const show = $derived(!!(manual || link || mine || (canEdit && node.iperf3)));
</script>

{#if show}
  <section class="link">
    <h3>{parent ? t('link.title', { parent: parent.name }) : t('link.title_plain')}</h3>
    {#if manual}
      <div class="row"><span class="k">{t('link.manual')}</span>
        <span class="v"><b>{formatMbit(manual)}</b><small>{t('link.src_manual')}</small></span></div>
    {/if}
    {#each negotiated as v, i (v.source)}
      <div class="row" class:alt={i > 0}><span class="k">{i === 0 ? t('link.negotiated') : ''}</span>
        <span class="v"><b>{formatMbit(v.mbit)}</b><small>{detail(v)} · {when(v.at)}</small></span></div>
    {/each}
    {#each measured as v, i (v.source)}
      <div class="row" class:alt={i > 0}><span class="k">{i === 0 ? t('link.measured_title') : ''}</span>
        <span class="v"><b>↓ {formatMbit(v.down_mbit) || '–'} · ↑ {formatMbit(v.up_mbit) || '–'}</b>
          <small>{t(`link.src_${v.source}`)} · {when(v.at)}</small></span></div>
    {/each}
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
          <small>{detail(link.traffic)}</small></span></div>
    {/if}
    {#each link?.notes || [] as n, i (i)}
      <p class="note">{reasonText(n.reason, n.params)}</p>
    {/each}
    {#if canEdit && node.iperf3}
      <div class="mine">
        <button class="btn small secondary" type="button" onclick={runIperf} disabled={iperfBusy}>
          {iperfBusy ? t('speedtest.running') : t('link.iperf3_run')}</button>
        <small class="hint">{t('link.iperf3_hint')}</small>
        {#if iperfMsg}<p class="note err">{iperfMsg}</p>{/if}
      </div>
    {/if}
    {#if mine}
      <div class="mine"><SpeedTest {nameOf} {ondone} /></div>
    {/if}
  </section>
{/if}

<style>
  .link { margin-top: 18px; }
  h3 { font-size: 12.5px; margin: 0 0 4px; color: var(--muted); font-weight: 600; text-transform: uppercase; letter-spacing: 0.4px; }
  .row { display: flex; justify-content: space-between; gap: 12px; padding: 8px 0; border-bottom: 1px solid var(--line); font-size: 12.5px; }
  .row.alt { opacity: 0.75; }
  .k { color: var(--muted); flex: none; }
  .v { text-align: right; display: flex; flex-direction: column; gap: 2px; }
  .v small { color: var(--muted); font-size: 11px; }
  .note { color: var(--muted); font-size: 11.5px; margin: 8px 0 0; line-height: 1.4; }
  .note.err { color: var(--red); }
  .mine { margin-top: 12px; display: flex; flex-direction: column; gap: 6px; align-items: flex-start; }
  .hint { color: var(--muted); font-size: 11.5px; line-height: 1.4; }
</style>
