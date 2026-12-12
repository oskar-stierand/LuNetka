<script>
  import { t } from '../../lib/i18n.svelte.js';
  import { MONITOR_TYPES, newMonitor } from '../../lib/editing.js';

  /** monitor: form object or null; address: node address (default target) */
  let { monitor = $bindable(), address = '' } = $props();

  function setType(type) {
    monitor = newMonitor(type);
  }
</script>

<label class="field">
  <span>{t('drawer.monitor')}</span>
  <select class="input" value={monitor?.type || ''} onchange={(e) => setType(e.currentTarget.value)}>
    <option value="">{t('monitor.none')}</option>
    {#each MONITOR_TYPES as m (m)}<option value={m}>{t(`monitor.${m}`)}</option>{/each}
  </select>
  {#if monitor}<small>{t(`settings.monitor_help.${monitor.type}`)}</small>{/if}
</label>

{#if monitor?.type === 'ping'}
  <div class="grid3">
    <label class="field"><span>{t('settings.target')}</span>
      <input class="input" bind:value={monitor.target} placeholder={address || '192.168.1.10'} /></label>
    <label class="field"><span>{t('settings.port')}</span>
      <input class="input" type="number" min="1" max="65535" bind:value={monitor.port} placeholder="ICMP" /></label>
    <label class="field"><span>{t('settings.timeout')}</span>
      <input class="input" type="number" min="0.1" step="0.5" bind:value={monitor.timeout} /></label>
  </div>
{:else if monitor?.type === 'http'}
  <label class="field"><span>URL</span><input class="input" bind:value={monitor.url} placeholder="http://192.168.1.10:8080/health" /></label>
  <div class="grid2">
    <label class="field"><span>{t('settings.max_status')}</span>
      <input class="input" type="number" min="100" max="600" bind:value={monitor.max_status} /></label>
    <label class="field"><span>{t('settings.timeout')}</span>
      <input class="input" type="number" min="0.1" step="0.5" bind:value={monitor.timeout} /></label>
  </div>
  <label class="check"><input type="checkbox" bind:checked={monitor.verify_tls} />{t('integrations.verify_tls')}</label>
{:else if monitor?.type === 'tailscale'}
  <label class="field"><span>{t('settings.target')}</span>
    <input class="input" bind:value={monitor.target} placeholder={address || '100.x.y.z'} /></label>
{:else if monitor?.type === 'home_assistant'}
  <label class="field"><span>{t('settings.entity')}</span>
    <input class="input" bind:value={monitor.entity} placeholder="binary_sensor.router_online" /></label>
  <label class="check"><input type="checkbox" bind:checked={monitor.verify_tls} />{t('integrations.verify_tls')}</label>
{:else if monitor?.type === 'truenas'}
  <label class="check"><input type="checkbox" bind:checked={monitor.verify_tls} />{t('integrations.verify_tls')}</label>
{/if}
