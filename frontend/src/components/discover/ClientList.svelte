<script>
  // Devices the client lists know (SNMP switch tables, a UniFi controller, Home
  // Assistant), read in the background: a review without a scan.
  import { onMount } from 'svelte';
  import { api } from '../../lib/api.js';
  import { t } from '../../lib/i18n.svelte.js';
  import { statusText } from '../../lib/status.js';
  import FoundReview from './FoundReview.svelte';

  let { known = new Set(), nodes = [], fallback = '', onadd, oncount, onaddress = null } = $props();

  let data = $state(null);
  let busy = $state(false);
  let error = $state('');

  async function load(refresh = false) {
    busy = true;
    error = '';
    try {
      data = await api.discoverClients(refresh);
      oncount?.(data.new);
    } catch {
      error = t('app.api_error');
    } finally {
      busy = false;
    }
  }

  onMount(() => load(false));

  const ok = (s) => ['clients_ok', 'clients_partial'].includes(s.reason);
  const when = (at) => (at ? new Date(at * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) : '');
</script>

<p class="hint">{t('discover.clients_hint')}</p>
{#if data && !data.sources.length}
  <p class="hint">{t('discover.sources_none')}</p>
{:else if data}
  <div class="bar">
    <p class="hint sources">{t('discover.sources_title')}
      {#each data.sources as s (s.source)}
        <span class:bad={!ok(s) && s.reason !== 'clients_pending'}>{t(`discover.src_${s.source}`)}: {statusText({ ...s, params: { integration: s.source, ...s.params } })}{s.at ? ` · ${t('discover.clients_updated', { time: when(s.at) })}` : ''}</span>
      {/each}</p>
    <button class="btn secondary small" type="button" onclick={() => load(true)} disabled={busy}>{busy ? t('discover.clients_loading') : t('discover.clients_refresh')}</button>
  </div>
{/if}
{#if error}<p class="problems" role="alert">{error}</p>{/if}
{#if data?.devices.length}
  <FoundReview results={data.devices} {known} {nodes} {fallback} {onadd} {onaddress} />
{:else if data?.sources.length && !busy}
  <p class="hint">{t('discover.clients_none')}</p>
{/if}

<style>
  .bar { display: flex; gap: 10px; align-items: flex-start; justify-content: space-between; }
  .sources { display: flex; flex-wrap: wrap; gap: 4px 12px; align-items: baseline; margin: 0; }
  .bad { color: var(--amber); }
</style>
