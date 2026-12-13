<script>
  import { onMount } from 'svelte';
  import { api } from './lib/api.js';
  import { initLanguage, locale, t } from './lib/i18n.svelte.js';
  import Header from './components/Header.svelte';
  import Legend from './components/Legend.svelte';
  import TopologyMap from './components/TopologyMap.svelte';
  import Drawer from './components/Drawer.svelte';
  import ConfigErrors from './components/ConfigErrors.svelte';
  import Login from './components/Login.svelte';
  import Wizard from './components/setup/Wizard.svelte';
  import Settings from './components/settings/Settings.svelte';
  import { needsAction } from './lib/tailnet.js';

  initLanguage(null); // browser / saved language until the config is known

  let phase = $state('loading'); // loading | api_error | ready (data loaded)
  let data = $state(null); // /api/config
  let auth = $state(null); // /api/auth
  let route = $state(location.hash || '#/'); // #/  #/settings  #/settings/<device id>  #/login
  let status = $state({});
  let live = $state(null);
  let lastUpdate = $state(null);
  let selected = $state(null);

  const nodes = $derived(Object.fromEntries((data?.config?.nodes || []).map((n) => [n.id, n])));
  const refresh = $derived(data?.config?.refresh_seconds || 30);
  // #/settings/<kind>/<id>: open Settings at a given place (from the map):
  // device/<id> edit a device · add/<site> new device · find/<site> find devices
  // site/<site> edit a location · newsite add a location
  const intent = $derived.by(() => {
    const m = route.match(/^#\/settings\/(device|add|find|site|newsite)(?:\/(.+))?$/);
    return m ? { kind: m[1], id: m[2] ? decodeURIComponent(m[2]) : null } : null;
  });
  const settingsLink = (kind, id) => `#/settings/${kind}${id ? `/${encodeURIComponent(id)}` : ''}`;
  const time = $derived(lastUpdate ? lastUpdate.toLocaleTimeString(locale()) : '');

  // What to show. The setup wizard takes over while there is no config.
  const screen = $derived.by(() => {
    if (phase !== 'ready') return phase;
    if (data.state === 'setup') return auth.password_set && !auth.logged_in ? 'login' : 'wizard';
    if (route === '#/settings' || intent) return auth.logged_in ? 'settings' : auth.password_set ? 'login' : 'create_password';
    if (route === '#/login') return auth.logged_in ? data.state : 'login';
    return data.state; // ready | error
  });

  function go(hash) {
    if (location.hash !== hash) history.pushState(null, '', hash === '#/' ? location.pathname : hash);
    route = hash;
  }

  async function load() {
    try {
      [data, auth] = await Promise.all([api.config(), api.auth()]);
    } catch {
      phase = 'api_error';
      return;
    }
    initLanguage(data.config?.language);
    phase = 'ready';
  }

  async function refreshAuth() {
    auth = await api.auth();
  }

  async function afterLogin() {
    await refreshAuth();
    if (route === '#/login') go('#/');
  }

  async function afterSetup() {
    await load();
    go('#/');
  }

  async function loggedOut() {
    await refreshAuth();
    go('#/');
  }

  async function loadStatus() {
    try {
      status = await api.status();
      live = true;
      lastUpdate = new Date();
    } catch {
      live = false;
    }
  }

  // Logged-in users get a hint on the map when devices could join the Tailscale layer
  let tsPending = $state(0);
  $effect(() => {
    if (screen !== 'ready' || !auth?.logged_in) return;
    const list = data.config.nodes;
    api.tailscaleMatches().then((res) => {
      const ignored = new Set(JSON.parse(localStorage.getItem('luneta.ignoredTailscaleMatches') || '[]'));
      tsPending = (res.matches || []).filter((m) => needsAction(m, list, ignored)).length;
    }).catch(() => (tsPending = 0));
  });

  onMount(() => {
    load();
    const onpop = () => (route = location.hash || '#/');
    window.addEventListener('popstate', onpop);
    return () => window.removeEventListener('popstate', onpop);
  });

  $effect(() => {
    if (screen !== 'ready') return;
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

<Header title={data?.config?.title || ''} polling={screen === 'ready'} {live} {time}>
  {#if phase === 'ready' && (screen === 'ready' || screen === 'error')}
    {#if auth.logged_in}
      <button class="hbtn" type="button" onclick={() => go('#/settings')}>⚙ {t('settings.title')}</button>
    {:else}
      <button class="hbtn" type="button" onclick={() => go('#/settings')}>{t('login.open')}</button>
    {/if}
  {/if}
</Header>

{#if screen === 'loading'}
  <p class="center muted">{t('app.loading')}</p>
{:else if screen === 'api_error'}
  <div class="center">
    <p>{t('app.api_error')}</p>
    <button class="btn" type="button" onclick={load}>{t('app.retry')}</button>
  </div>
{:else if screen === 'wizard'}
  <Wizard {auth} ondone={afterSetup} />
{:else if screen === 'login'}
  <Login min={auth.min_password} ondone={afterLogin} oncancel={data.state === 'setup' ? null : () => go('#/')} />
{:else if screen === 'create_password'}
  <Login mode="create" min={auth.min_password} ondone={refreshAuth} oncancel={() => go('#/')} />
{:else if screen === 'settings'}
  {#key route}
    <Settings {intent} onsaved={load} onclose={() => go('#/')} onloggedout={loggedOut} />
  {/key}
{:else if screen === 'error'}
  <ConfigErrors issues={data.issues} />
{:else}
  {#if auth.logged_in && tsPending}
    <div class="tsbar">{t('map.ts_matches', { count: tsPending })}
      <button class="hbtn" type="button" onclick={() => go('#/settings')}>{t('map.ts_review')}</button></div>
  {/if}
  <Legend />
  <TopologyMap view={data.view} {nodes} {status} onselect={(id) => (selected = id)}
    canEdit={auth.logged_in} onsite={(kind, id) => go(settingsLink(kind, id))}
    onwidth={(id, w) => api.siteWidth(id, w).then(load).catch(() => {})} />
  <p class="foot">{t('app.footer', { seconds: refresh })}</p>
  <Drawer node={selected ? nodes[selected] : null} status={selected ? status[selected] : null} onclose={() => (selected = null)}
    canEdit={auth.logged_in} onedit={(id) => { selected = null; go(settingsLink('device', id)); }} />
{/if}

<style>
  .center { text-align: center; margin: 64px auto; }
  .muted { color: var(--muted); }
  .foot { color: var(--muted); font-size: 11.5px; padding: 0 28px 30px; max-width: 980px; line-height: 1.5; }
  .hbtn {
    background: var(--panel2); color: var(--text); border: 1px solid var(--line); border-radius: 8px;
    padding: 4px 10px; font: inherit; font-size: 12.5px; cursor: pointer;
  }
  .hbtn:hover { border-color: var(--accent); }
  .tsbar {
    display: flex; align-items: center; gap: 10px; flex-wrap: wrap; padding: 8px 28px; font-size: 12.5px;
    color: var(--ts); background: rgba(179, 107, 255, 0.06); border-bottom: 1px solid rgba(179, 107, 255, 0.25);
  }
</style>
