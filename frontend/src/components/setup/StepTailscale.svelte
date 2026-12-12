<script>
  import { t } from '../../lib/i18n.svelte.js';
  import { key } from '../../lib/ids.js';
  import { DEVICE_TYPES } from '../../lib/wizard.js';
  import TestButton from '../TestButton.svelte';

  let { tailscale = $bindable() } = $props();

  function add() {
    tailscale.devices.push({ key: key(), name: '', type: 'laptop', address: '' });
  }
</script>

<div class="choices" role="radiogroup" aria-label={t('wizard.tailscale.question')}>
  <button type="button" class="choice" class:on={!tailscale.enabled} role="radio" aria-checked={!tailscale.enabled}
    onclick={() => (tailscale.enabled = false)}>{t('common.no')}</button>
  <button type="button" class="choice" class:on={tailscale.enabled} role="radio" aria-checked={tailscale.enabled}
    onclick={() => { tailscale.enabled = true; if (!tailscale.devices.length) add(); }}>{t('common.yes')}</button>
</div>

{#if tailscale.enabled}
  <p class="hint">{t('wizard.tailscale.devices_hint')}</p>
  {#each tailscale.devices as d, i (d.key)}
    <div class="box">
      <div class="grid3">
        <label class="field"><span>{t('common.name')}</span><input class="input" bind:value={d.name} /></label>
        <label class="field"><span>{t('wizard.site.type')}</span>
          <select class="input" bind:value={d.type}>
            {#each DEVICE_TYPES as ty (ty)}<option value={ty}>{t(`node_type.${ty}`)}</option>{/each}
          </select></label>
        <label class="field"><span>{t('wizard.tailscale.address')}</span>
          <input class="input" bind:value={d.address} placeholder="100.x.y.z" /></label>
      </div>
      <div class="row">
        <TestButton node={{ name: d.name || 'test', address: d.address, monitor: { type: 'tailscale' } }} disabled={!d.address.trim()} />
        <button class="btn link" type="button" onclick={() => tailscale.devices.splice(i, 1)}>{t('common.remove')}</button>
      </div>
    </div>
  {/each}
  <button class="btn secondary small" type="button" onclick={add}>+ {t('wizard.site.add_device')}</button>
  <p class="hint later">{t('wizard.tailscale.later')}</p>
{/if}

<style>
  .row { display: flex; justify-content: space-between; align-items: center; gap: 12px; }
  .later { margin-top: 16px; }
</style>
