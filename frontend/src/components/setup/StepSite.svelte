<script>
  import { t } from '../../lib/i18n.svelte.js';
  import { DEVICE_TYPES, INTERNET_KINDS, newDevice } from '../../lib/wizard.js';
  import TestButton from '../TestButton.svelte';
  import LanScan from '../discover/LanScan.svelte';
  import { knownAddresses, linkFor } from '../../lib/discover.js';

  let { site = $bindable() } = $props();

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

  function addFound(items) {
    for (const f of items) {
      // the router itself is already on the map: fill in its address/name instead
      if (f.type === 'router' && !site.router.address.trim()) {
        site.router.address = f.ip;
        if (!site.router.name.trim()) site.router.name = f.name;
        continue;
      }
      const via = linkFor(f.type) === 'wifi' && site.ap.enabled ? 'ap' : site.switch.enabled ? 'switch' : 'router';
      site.devices.push({ ...newDevice(via), name: f.name, type: f.type, address: f.ip, link: linkFor(f.type) });
    }
  }

  const ping = (address, name) => ({ name: name || 'test', address, monitor: { type: 'ping' } });
</script>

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
<label class="check"><input type="checkbox" bind:checked={site.switch.enabled} />{t('wizard.site.has_switch')}</label>
{#if site.switch.enabled}
  <div class="grid2 indent">
    <label class="field"><span>{t('common.name')}</span>
      <input class="input" bind:value={site.switch.name} placeholder={t('wizard.defaults.switch')} /></label>
    <label class="field"><span>{t('wizard.site.address_optional')}</span>
      <input class="input" bind:value={site.switch.address} placeholder="192.168.1.2" /></label>
  </div>
{/if}
<label class="check"><input type="checkbox" bind:checked={site.ap.enabled} />{t('wizard.site.has_ap')}</label>
{#if site.ap.enabled}
  <div class="grid2 indent">
    <label class="field"><span>{t('common.name')}</span>
      <input class="input" bind:value={site.ap.name} placeholder={t('wizard.defaults.ap')} /></label>
    <label class="field"><span>{t('wizard.site.address_optional')}</span>
      <input class="input" bind:value={site.ap.address} placeholder="192.168.1.3" /></label>
  </div>
{/if}

<h3>{t('wizard.site.devices')}</h3>
<p class="hint">{t('wizard.site.devices_hint')}</p>
<button class="btn secondary small find" type="button" onclick={() => (scanning = !scanning)}>
  {scanning ? t('discover.hide') : `🔍 ${t('discover.find')}`}</button>
{#if scanning}
  <div class="box"><LanScan seeds={[site.router.address]} gateway={site.router.address.trim()} {known} onadd={addFound} /></div>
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

<style>
  .indent { margin-left: 24px; }
  .device .row { display: flex; justify-content: space-between; align-items: center; gap: 12px; }
  h3:first-child { margin-top: 0; }
  .find { margin-bottom: 12px; }
</style>
