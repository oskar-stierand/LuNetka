<script>
  import { t } from '../../lib/i18n.svelte.js';
  import Help from '../Help.svelte';
  import { DEVICE_TYPES, INTERNET_KINDS, newDevice } from '../../lib/wizard.js';
  import { canMesh } from '../../lib/links.js';
  import TestButton from '../TestButton.svelte';
  import LanScan from '../discover/LanScan.svelte';
  import { untrack } from 'svelte';
  import { applyScanToSite, knownAddresses, syncScanToSite } from '../../lib/discover.js';

  // scanFirst: the "find devices" path: the search comes first and its result
  // becomes the proposed map; autostart: search right away (only where LuNetka is)
  // scanJob: this location's search (kept by the wizard: Back and Next do not search again)
  let { site = $bindable(), scanFirst = false, autostart = false, scanJob = $bindable() } = $props();

  const QUICK = [
    { type: 'nas', name: 'NAS' },
    { type: 'server', name: 'Server' },
    { type: 'pi', name: 'Home Assistant' },
    { type: 'desktop', name: 'PC' },
  ];

  const vias = $derived([
    'router',
    ...(site.switch.enabled ? ['switch'] : []),
    ...(site.ap.enabled ? ['ap'] : []),
  ]);

  // a device connected through something that was switched off moves back to the router
  $effect(() => {
    for (const d of site.devices) if (!vias.includes(d.via)) d.via = 'router';
  });

  function add(preset = {}) {
    const via = site.switch.enabled ? 'switch' : 'router';
    site.devices.push({ ...newDevice(via), ...preset, name: preset.name ? t(`wizard.quick.${preset.type}`, {}) : '' });
  }

  let scanning = $state(false);
  const known = $derived(knownAddresses([site.router, site.switch, site.ap, ...site.devices]));
  // the search-first list is the choice itself: what it ticked is not "already on the map"
  const byHand = $derived(knownAddresses([site.router, site.switch, site.ap, ...site.devices].filter((x) => !x.fromScan)));
  const picked = untrack(() => (site.scanPicked ? new Set(site.scanPicked) : null));
  const pickFound = (items) => syncScanToSite(site, items, newDevice);

  // the router fills the router fields; everything else is connected to it
  // (the user moves devices under a switch / access point afterwards)
  function addFound(items) {
    applyScanToSite(site, items, site.router.address, newDevice);
  }

  const ping = (address, name) => ({ name: name || 'test', address, monitor: { type: 'ping' } });
</script>

{#if scanFirst}
  <h3>{t('wizard.scan.title')}</h3>
  <p class="hint">{t(autostart ? 'wizard.scan.lead' : 'wizard.scan.lead_other')}</p>
  <div class="box"><LanScan bind:jobId={scanJob} seeds={[site.router.address]} gateway={site.router.address.trim()} known={byHand} onpick={pickFound} {picked} tip={false}
    {autostart} preconfirm /></div>
{/if}

<label class="field sname"><span>{t('wizard.sites.name')}</span>
  <input class="input" bind:value={site.name} placeholder={t('wizard.defaults.site')} /></label>

<h3>{t('wizard.site.internet')}</h3>
<div class="choices" role="radiogroup" aria-label={t('wizard.site.internet')}>
  {#each INTERNET_KINDS as k (k)}
    <button type="button" class="choice" class:on={site.internet.kind === k} role="radio" aria-checked={site.internet.kind === k}
      onclick={() => (site.internet.kind = k)}>{t(`wizard.internet.kinds.${k}`)}</button>
  {/each}
</div>
<div class="grid2">
  <label class="field"><span>{t('wizard.site.provider')}</span>
    <input class="input" bind:value={site.internet.provider} placeholder={t('wizard.site.provider_ph')} /></label>
  <label class="field"><span>{t('wizard.site.speed')}</span>
    <input class="input" bind:value={site.internet.speed} placeholder={t('wizard.site.speed_ph')} /></label>
</div>

<!-- after a search the found list above is the way in; the hand-written forms stay one click away -->
<details class="manual" open={!scanFirst}>
<summary class:plain={!scanFirst}>{t('wizard.site.manual')}{#if site.devices.length}<small> · {site.devices.length}</small>{/if}
  <small class="mh">{t('wizard.site.manual_hint')}</small></summary>
<h3>{t('wizard.site.router')}</h3>
<p class="hint">{t('wizard.site.router_hint')}</p>
<div class="grid2">
  <label class="field"><span>{t('common.name')}</span>
    <input class="input" bind:value={site.router.name} placeholder={t('wizard.defaults.router')} /></label>
  <label class="field"><span>{t('wizard.site.address')}</span>
    <input class="input" bind:value={site.router.address} placeholder="192.168.1.1" inputmode="url" /></label>
</div>
<TestButton node={ping(site.router.address, site.router.name)} disabled={!site.router.address.trim()} />

<h3>{t('wizard.site.more')}</h3>
<div class="withhelp"><label class="check"><input type="checkbox" bind:checked={site.switch.enabled} />{t('wizard.site.has_switch')}</label><Help term="switch" /></div>
{#if site.switch.enabled}
  <div class="grid2 indent">
    <label class="field"><span>{t('common.name')}</span>
      <input class="input" bind:value={site.switch.name} placeholder={t('wizard.defaults.switch')} /></label>
    <label class="field"><span>{t('wizard.site.address_optional')}</span>
      <input class="input" bind:value={site.switch.address} placeholder="192.168.1.2" /></label>
  </div>
{/if}
<div class="withhelp"><label class="check"><input type="checkbox" bind:checked={site.ap.enabled} />{t('wizard.site.has_ap')}</label><Help term="ap" /></div>
{#if site.ap.enabled}
  <div class="grid2 indent">
    <label class="field"><span>{t('common.name')}</span>
      <input class="input" bind:value={site.ap.name} placeholder={t('wizard.defaults.ap')} /></label>
    <label class="field"><span>{t('wizard.site.address_optional')}</span>
      <input class="input" bind:value={site.ap.address} placeholder="192.168.1.3" /></label>
    <label class="check"><input type="checkbox" bind:checked={site.ap.mesh} />{t('settings.mesh')}</label>
    {#if site.ap.mesh}
      <label class="field"><span>{t('wizard.site.link')}</span>
        <select class="input" value={site.ap.link || 'wifi'} onchange={(e) => (site.ap.link = e.currentTarget.value)}>
          <option value="wifi">{t('link.wifi')}</option><option value="cable">{t('link.cable')}</option>
        </select></label>
    {/if}
  </div>
{/if}

<h3>{t('wizard.site.devices')}</h3>
<p class="hint">{t('wizard.site.devices_hint')}</p>
{#if !scanFirst}
<button class="btn secondary small find" type="button" onclick={() => (scanning = !scanning)}>
  {scanning ? t('discover.hide') : `🔍 ${t('discover.find')}`}</button>
{/if}
{#if scanning && !scanFirst}
  <div class="box"><LanScan bind:jobId={scanJob} seeds={[site.router.address]} gateway={site.router.address.trim()} {known} onadd={addFound} addedKey="wizard.scan.used" tip={false} /></div>
{/if}
{#each site.devices as d, i (d.key)}
  <div class="box device">
    <div class="grid3">
      <label class="field"><span>{t('common.name')}</span><input class="input" bind:value={d.name} /></label>
      <label class="field"><span>{t('wizard.site.type')}</span>
        <select class="input" bind:value={d.type}>
          {#each DEVICE_TYPES as ty (ty)}<option value={ty}>{t(`node_type.${ty}`)}</option>{/each}
        </select></label>
      <label class="field"><span>{t('wizard.site.address_optional')}</span>
        <input class="input" bind:value={d.address} placeholder="192.168.1.10" /></label>
    </div>
    <div class="grid2">
      <label class="field"><span>{t('wizard.site.via')}</span>
        <select class="input" bind:value={d.via}>
          {#each vias as v (v)}<option value={v}>{t(`wizard.site.via_${v}`)}</option>{/each}
        </select></label>
      <label class="field"><span>{t('wizard.site.link')}</span>
        <select class="input" bind:value={d.link}>
          <option value="cable">{t('link.cable')}</option><option value="wifi">{t('link.wifi')}</option>
        </select></label>
    </div>
    {#if canMesh(d.type, { kind: d.link })}
      <label class="check"><input type="checkbox" bind:checked={d.mesh} />{t('settings.mesh')}</label>
    {/if}
    <div class="row">
      <TestButton node={ping(d.address, d.name)} disabled={!d.address.trim()} />
      <button class="btn link" type="button" onclick={() => site.devices.splice(i, 1)}>{t('common.remove')}</button>
    </div>
  </div>
{/each}
<div class="choices">
  <button class="btn secondary small" type="button" onclick={() => add()}>+ {t('wizard.site.add_device')}</button>
  {#each QUICK as q (q.type)}
    <button class="choice" type="button" onclick={() => add(q)}>+ {t(`wizard.quick.${q.type}`)}</button>
  {/each}
</div>
</details>

<style>
  .manual { margin-top: 18px; border-top: 1px solid var(--line); padding-top: 12px; }
  .manual > summary { cursor: pointer; font-weight: 600; }
  .manual > summary.plain { display: none; }
  .manual > summary small { color: var(--muted); font-weight: 400; }
  .manual > summary .mh { display: block; margin: 2px 0 0 16px; }
  .indent { margin-left: 24px; }
  .device .row { display: flex; justify-content: space-between; align-items: center; gap: 12px; }
  h3:first-child { margin-top: 0; }
  .find { margin-bottom: 12px; }
  .sname { max-width: 360px; }
</style>
