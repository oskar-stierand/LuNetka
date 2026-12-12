<script>
  import { onMount } from 'svelte';
  import { initLanguage, locale, t } from './lib/i18n.svelte.js';
  import Header from './components/Header.svelte';
  import Legend from './components/Legend.svelte';
  import TopologyMap from './components/TopologyMap.svelte';
  import Drawer from './components/Drawer.svelte';
  import SetupWelcome from './components/SetupWelcome.svelte';
  import ConfigErrors from './components/ConfigErrors.svelte';

  initLanguage(null); // browser / saved language until the config is known

  let phase = $state('loading'); // loading | api_error | setup | error | ready
  let data = $state(null); // /api/config response
  let status = $state({});
  let live = $state(null);
  let lastUpdate = $state(null);
  let selected = $state(null);

  const nodes = $derived(Object.fromEntries((data?.config?.nodes || []).map((n) => [n.id, n])));
  const refresh = $derived(data?.config?.refresh_seconds || 30);
  const time = $derived(lastUpdate ? lastUpdate.toLocaleTimeString(locale()) : '');

  async function loadConfig() {
    phase = 'loading';
    try {
      const r = await fetch('api/config', { cache: 'no-store' });
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      data = await r.json();
    } catch {
      phase = 'api_error';
      return;
    }
    initLanguage(data.config?.language);
    phase = data.state;
  }

  async function loadStatus() {
    try {
      const r = await fetch('api/status', { cache: 'no-store' });
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      status = await r.json();
      live = true;
      lastUpdate = new Date();
    } catch {
      live = false;
    }
  }

  onMount(loadConfig);

  $effect(() => {
    if (phase !== 'ready') return;
    let stopped = false;
    let timer;
    const expected = Object.keys(nodes).length;
    const cycle = async () => {
      await loadStatus();
      if (stopped) return;
      // until the backend has finished its first check of every node, ask again soon
      const complete = live && Object.keys(status).length >= expected;
      timer = setTimeout(cycle, complete ? refresh * 1000 : 2000);
    };
    cycle();
    return () => {
      stopped = true;
      clearTimeout(timer);
    };
  });
</script>

<Header title={data?.config?.title || 'LuNeta'} polling={phase === 'ready'} {live} {time} />

{#if phase === 'loading'}
  <p class="center muted">{t('app.loading')}</p>
{:else if phase === 'api_error'}
  <div class="center">
    <p>{t('app.api_error')}</p>
    <button class="btn" type="button" onclick={loadConfig}>{t('app.retry')}</button>
  </div>
{:else if phase === 'setup'}
  <SetupWelcome />
{:else if phase === 'error'}
  <ConfigErrors issues={data.issues} />
{:else}
  <Legend />
  <TopologyMap view={data.view} {nodes} {status} onselect={(id) => (selected = id)} />
  <p class="foot">{t('app.footer', { seconds: refresh })}</p>
  <Drawer node={selected ? nodes[selected] : null} status={selected ? status[selected] : null} onclose={() => (selected = null)} />
{/if}

<style>
  .center { text-align: center; margin: 64px auto; }
  .muted { color: var(--muted); }
  .foot { color: var(--muted); font-size: 11.5px; padding: 0 28px 30px; max-width: 980px; line-height: 1.5; }
  .btn {
    background: var(--accent); color: #04111f; border: 0; border-radius: 8px; padding: 8px 16px;
    font: inherit; font-weight: 600; cursor: pointer;
  }
</style>
