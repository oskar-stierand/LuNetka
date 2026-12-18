<script>
  import { t } from '../../lib/i18n.svelte.js';
  import { HA_DOWN_STATES, MONITOR_TYPES, isDownState, monitorProblem, newMonitor } from '../../lib/editing.js';
  import { api } from '../../lib/api.js';

  /** monitor: form object or null; address: node address (default target);
   *  showErrors: mark missing required values (after "Done" was pressed) */
  let { monitor = $bindable(), address = '', showErrors = false } = $props();
  const problem = $derived(showErrors ? monitorProblem(monitor) : null);

  // Home Assistant: offer the entities of the connected HA (loaded once)
  let entities = $state(null); // null = not loaded; [] = none
  let entitiesError = $state('');
  $effect(() => {
    if (monitor?.type !== 'home_assistant' || entities !== null) return;
    api.haEntities(monitor.verify_tls !== false).then((res) => {
      entities = res.entities || [];
      entitiesError = res.available ? '' : res.reason;
    }).catch(() => { entities = []; entitiesError = 'integration_unreachable'; });
  });
  const picked = $derived(entities?.find((e) => e.id === monitor?.entity));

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
  <label class="field"><span>URL</span><input class="input" class:bad={problem} bind:value={monitor.url} placeholder="http://192.168.1.10:8080/health" /></label>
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
    <input class="input" class:bad={problem} bind:value={monitor.entity} list="ha-entities"
      placeholder="binary_sensor.router_online" autocomplete="off" />
    <datalist id="ha-entities">
      {#each entities || [] as e (e.id)}<option value={e.id}>{e.name ? `${e.name} · ` : ''}{e.state}</option>{/each}
    </datalist>
    {#if problem}<small class="bad">{t(problem)}</small>
    {:else if picked}<small>{picked.name || picked.id} · {t('settings.entity_now', { state: picked.state })}</small>
    {:else if entities === null}<small>{t('settings.entities_loading')}</small>
    {:else if entitiesError}<small>{t('settings.entities_unavailable', { reason: t(`reason.${entitiesError}`, { integration: 'Home Assistant', status: '' }) })}</small>
    {:else}<small>{t('settings.entities_hint', { count: entities.length })}</small>{/if}
  </label>
  <label class="field"><span>{t('settings.down_states')}</span>
    <input class="input" bind:value={monitor.down_states} placeholder={HA_DOWN_STATES.join(', ')} autocomplete="off" />
    {#if picked && isDownState(picked.state, monitor.down_states)}<small class="bad">{t('settings.down_states_match', { state: picked.state })}</small>
    {:else}<small>{t('settings.down_states_hint')}</small>{/if}
  </label>
  <label class="check"><input type="checkbox" bind:checked={monitor.verify_tls} />{t('integrations.verify_tls')}</label>
{:else if monitor?.type === 'unifi'}
  <div class="grid2">
    <label class="field"><span>{t('settings.target')}</span>
      <input class="input" bind:value={monitor.target} placeholder={address || '192.168.1.20'} /></label>
    <label class="field"><span>{t('settings.timeout')}</span>
      <input class="input" type="number" min="0.1" step="0.5" bind:value={monitor.timeout} /></label>
  </div>
{:else if monitor?.type === 'truenas'}
  <label class="check"><input type="checkbox" bind:checked={monitor.verify_tls} />{t('integrations.verify_tls')}</label>
{/if}

<style>
  .input.bad { border-color: var(--red); }
  small.bad { color: var(--red); }
</style>
