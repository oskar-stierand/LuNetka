<script>
  // Scan a subnet, show what answered, let the user pick devices to add.
  // onadd(items) gets [{ip, name, type, manufacturer, model, ...}] with the
  // user's edits to name and type.
  import { onDestroy, onMount } from 'svelte';
  import { api, ApiError } from '../../lib/api.js';
  import { t, locale } from '../../lib/i18n.svelte.js';
  import { issueText, statusText } from '../../lib/status.js';
  import { onTheMap, pickRouter } from '../../lib/discover.js';
  import FoundReview from './FoundReview.svelte';

  // autostart: scan the first suggested range right away; addLabel: i18n key of the add button
  // onscanned(results): every device found, when a search finishes
  // prefer: the subnet to fill in first (the location being searched), before the suggestions
  // nodes: the map's nodes (parents to choose from); fallback: parent key ('node:<id>') for
  // devices with no suggested parent, else the found router
  let { seeds = [], gateway = '', known = new Set(), onadd, onscanned, autostart = false,
    addLabel = 'discover.add_confirmed', prefer = '', nodes = [], fallback = '', onaddress = null } = $props();

  let suggestions = $state([]);
  let containerNetwork = $state(false);
  let subnet = $state('');
  let job = $state(null);
  let results = $state([]);
  let error = $state('');
  let timer = null;
  // can LuNetka's host see the subnet? The scan runs there, not in this browser.
  let reachWarning = $state(null); // issue {code: subnet_unreachable, params} | null
  let reachTimer = null;
  let reachFor = '';

  async function checkReach(value) {
    const s = value.trim();
    reachFor = s;
    if (!/^\d+\.\d+\.\d+\.\d+(\/\d+)?$/.test(s)) return (reachWarning = null);
    try {
      const res = await api.reach(s);
      if (reachFor === s) reachWarning = res.issues?.[0] || null;
    } catch {
      if (reachFor === s) reachWarning = null; // invalid ranges are reported when scanning
    }
  }

  $effect(() => {
    const s = subnet;
    clearTimeout(reachTimer);
    reachTimer = setTimeout(() => checkReach(s), 350);
  });

  onMount(async () => {
    try {
      const res = await api.subnets(seeds);
      suggestions = res.subnets;
      containerNetwork = res.container_network;
      if (!subnet && prefer) subnet = prefer;
      if (!subnet && suggestions.length) subnet = suggestions[0].subnet;
    } catch {
      /* suggestions are optional */
      if (!subnet && prefer) subnet = prefer;
    }
    if (autostart && subnet.trim() && !containerNetwork) {
      await checkReach(subnet);
      if (!reachWarning) start(); // never start on its own into a network LuNetka cannot see
    }
  });
  let gone = false; // a reply that arrives after the component is gone must not start a new timer
  onDestroy(() => {
    gone = true;
    clearTimeout(timer);
    clearTimeout(reachTimer);
  });

  const running = $derived(job?.state === 'running');

  let starting = false;
  async function start() {
    if (starting) return; // a double click would start two scans
    starting = true;
    error = '';
    results = [];
    try {
      job = await api.scanLan(subnet.trim(), gateway);
      if (!gone) poll();
    } catch (e) {
      error = e instanceof ApiError && e.issues.length ? issueText(e.issues[0]) : t('app.api_error');
    } finally {
      starting = false;
    }
  }

  async function poll() {
    try {
      job = await api.scanJob(job.id);
    } catch {
      error = t('app.api_error');
      job = null;
      return;
    }
    if (gone) return;
    if (job.state === 'running') {
      timer = setTimeout(poll, 700);
    } else if (job.state === 'done') {
      results = job.results;
      onscanned?.($state.snapshot(job.results));
    } else {
      error = issueText({ code: job.error || 'scan_failed', params: {} });
    }
  }

  // a finished scan of a network LuNetka cannot see that found nothing: say why
  const emptyUnreachable = $derived(job?.state === 'done' && !results.length && !!job.warning);
  const anyNew = $derived(results.some((r) => !onTheMap(r, { known, nodes, results })));
  // devices with no evidence go to the chosen parent, else under the network's router
  const fallbackKey = $derived.by(() => {
    if (fallback) return fallback;
    const r = pickRouter(results, gateway);
    return r ? `ip:${r.ip}` : '';
  });

  function progress() {
    if (!job) return '';
    if (job.phase === 'ssdp') return t('discover.phase_ssdp');
    if (job.phase === 'clients') return t('discover.phase_clients');
    return t(`discover.phase_${job.phase === 'details' ? 'details' : 'ping'}`, { done: job.done, total: job.total });
  }
</script>

<div class="scan">
  {#if containerNetwork}<p class="warn">{t('discover.container_warning')}</p>{/if}
  <div class="bar">
    <label class="field grow"><span>{t('discover.subnet')}</span>
      <input class="input" bind:value={subnet} placeholder="192.168.1.0/24" disabled={running}
        onkeydown={(e) => e.key === 'Enter' && subnet.trim() && !running && start()} /></label>
    <button class="btn" type="button" onclick={start} disabled={!subnet.trim() || running}>
      {job?.state === 'done' ? t('discover.again') : t('discover.start')}</button>
  </div>
  {#if suggestions.length > 1 || (suggestions.length === 1 && suggestions[0].subnet !== subnet)}
    <div class="sugg">
      <span class="hint">{t('discover.suggested')}</span>
      {#each suggestions as s (s.subnet)}
        <button type="button" class="choice" class:on={s.subnet === subnet} disabled={running}
          onclick={() => (subnet = s.subnet)}>{s.subnet} <small>· {t(`discover.source_${s.source}`)}</small></button>
      {/each}
    </div>
  {/if}
  <p class="hint">{t('discover.subnet_hint')}</p>

  {#if reachWarning && !running && !(emptyUnreachable && job.warning.params?.subnet === reachWarning.params?.subnet)}
    <p class="warn" role="status">{issueText(reachWarning)}</p>
  {/if}

  {#if running}
    <div class="progress" role="status">
      <div class="meter"><div style="width: {job.total ? Math.round((job.done / job.total) * 100) : 0}%"></div></div>
      <span>{progress()}</span>
    </div>
  {/if}
  {#if error}<p class="problems" role="alert">{error}</p>{/if}

  {#if job?.state === 'done'}
    {#if emptyUnreachable}
      <p class="warn" role="status">{t('discover.found_none_unreachable')}
        {issueText(job.warning)}</p>
    {:else}
      <p class="hint">{results.length ? t('discover.found', { count: results.length, seconds: job.seconds }) : t('discover.found_none')}</p>
    {/if}
    {#if job.sources?.length}
      <p class="hint sources">{t('discover.sources_title')}
        {#each job.sources as s (s.source)}
          <span class="src" class:bad={!['clients_ok', 'clients_partial'].includes(s.reason)}>{t(`discover.src_${s.source}`)}: {statusText({ ...s, params: { integration: s.source, ...s.params } })}</span>
        {/each}</p>
    {:else if anyNew}
      <p class="hint">{t('discover.sources_none')}</p>
    {/if}
    {#if results.length}
      <FoundReview {results} {known} {nodes} fallback={fallbackKey} {onadd} {addLabel} {onaddress} />
    {/if}
  {/if}
</div>

<style>
  .bar { display: flex; gap: 10px; align-items: flex-end; }
  .grow { flex: 1; margin: 0; }
  .sugg { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; margin-top: 8px; }
  .sugg small { color: var(--muted); }
  .warn { border: 1px solid var(--amber); color: var(--amber); border-radius: 8px; padding: 8px 12px; font-size: 13px; }
  .progress { display: flex; flex-direction: column; gap: 6px; font-size: 13px; color: var(--muted); margin: 10px 0; }
  .meter { height: 6px; background: var(--line); border-radius: 3px; overflow: hidden; }
  .meter div { height: 100%; background: var(--accent); transition: width .3s; }
  .sources { display: flex; flex-wrap: wrap; gap: 4px 12px; align-items: baseline; }
  .src.bad { color: var(--amber); }
</style>
