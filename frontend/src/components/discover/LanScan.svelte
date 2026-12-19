<script>
  // Scan a subnet, show what answered, let the user pick devices to add.
  // onadd(items) gets [{ip, name, type, manufacturer, model, ...}] with the
  // user's edits to name and type.
  import { onDestroy, onMount } from 'svelte';
  import { api, ApiError } from '../../lib/api.js';
  import { t, locale } from '../../lib/i18n.svelte.js';
  import { firmwareVersion, humanUptime } from '../../lib/unifi.js';
  import { issueText } from '../../lib/status.js';
  import { DEVICE_TYPES } from '../../lib/wizard.js';
  import { isKnown, isTransient, nameForFound } from '../../lib/discover.js';

  // autostart: scan the first suggested range right away; preselect: tick every
  // new device when the scan is done (the wizard's "find devices" path);
  // addLabel: i18n key of the add button
  // onscanned(results): every device found, when a search finishes
  // prefer: the subnet to fill in first (the location being searched), before the suggestions
  let { seeds = [], gateway = '', known = new Set(), onadd, onscanned, autostart = false, preselect = false,
    addLabel = 'discover.add_selected', prefer = '' } = $props();

  let suggestions = $state([]);
  let containerNetwork = $state(false);
  let subnet = $state('');
  let job = $state(null);
  let rows = $state([]); // [{...result, pick, name, type, known}]
  let error = $state('');
  let addedMsg = $state('');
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
  onDestroy(() => {
    clearTimeout(timer);
    clearTimeout(reachTimer);
  });

  const running = $derived(job?.state === 'running');

  async function start() {
    error = '';
    addedMsg = '';
    rows = [];
    try {
      job = await api.scanLan(subnet.trim(), gateway);
      poll();
    } catch (e) {
      error = e instanceof ApiError && e.issues.length ? issueText(e.issues[0]) : t('app.api_error');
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
    if (job.state === 'running') {
      timer = setTimeout(poll, 700);
    } else if (job.state === 'done') {
      rows = job.results.map((r) => {
        const k = isKnown(known, r.ip, r.hostname);
        return { ...r, name: nameForFound(r, t(`node_type.${r.type}`)), known: k, pick: preselect && !k && !isTransient(r) };
      });
      onscanned?.($state.snapshot(job.results));
    } else {
      error = issueText({ code: job.error || 'scan_failed', params: {} });
    }
  }

  const picked = $derived(rows.filter((r) => r.pick));
  // a finished scan of a network LuNetka cannot see that found nothing: say why
  const emptyUnreachable = $derived(job?.state === 'done' && !rows.length && !!job.warning);

  function selectAllNew() {
    for (const r of rows) if (!r.known) r.pick = true;
  }

  function add() {
    const items = $state.snapshot(picked).map(({ pick, known: _k, ...r }) => ({ ...r, name: r.name.trim() || r.ip }));
    onadd?.(items);
    for (const r of rows) if (r.pick) { r.pick = false; r.known = true; }
    addedMsg = t('discover.added', { count: items.length });
  }

  function progress() {
    if (!job) return '';
    if (job.phase === 'ssdp') return t('discover.phase_ssdp');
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
      <p class="hint">{rows.length ? t('discover.found', { count: rows.length, seconds: job.seconds }) : t('discover.found_none')}
        {#if preselect && rows.length}{t('discover.preselect_hint')}{/if}</p>
    {/if}
    {#if rows.length}
      <div class="list">
        {#each rows as r (r.ip)}
          <div class="row" class:known={r.known}>
            <input type="checkbox" bind:checked={r.pick} disabled={r.known} aria-label={r.name || r.ip} />
            <div class="main">
              <div class="line">
                <input class="input name" bind:value={r.name} disabled={r.known} aria-label={t('common.name')} />
                <select class="input type" bind:value={r.type} disabled={r.known} aria-label={t('wizard.site.type')}>
                  {#each DEVICE_TYPES as ty (ty)}<option value={ty}>{t(`node_type.${ty}`)}</option>{/each}
                </select>
              </div>
              <small><b>{r.ip}</b>{[
                  r.hostname,
                  [r.manufacturer, r.model].filter(Boolean).join(' '),
                  r.unifi?.firmware ? t('discover.firmware', { version: firmwareVersion(r.unifi.firmware) }) : '',
                  r.unifi?.uptime != null ? t('discover.uptime', { duration: humanUptime(r.unifi.uptime, locale()) }) : '',
                  r.private_mac ? t('discover.private_mac') : '',
                  r.ports.length ? `${t('discover.ports')}: ${r.ports.join(', ')}` : '',
                  r.answers_ping ? '' : t('discover.no_ping'),
                ].filter(Boolean).map((x) => ` · ${x}`).join('')}{#if r.known}{' · '}<em>{t('discover.known')}</em>{/if}</small>
            </div>
          </div>
        {/each}
      </div>
      <div class="actions">
        <button class="btn link" type="button" onclick={selectAllNew}>{t('discover.select_all')}</button>
        <span class="spacer"></span>
        {#if addedMsg}<span class="ok-msg">✓ {addedMsg}</span>{/if}
        <button class="btn" type="button" onclick={add} disabled={!picked.length}>{t(addLabel, { count: picked.length })}</button>
      </div>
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
  .list { border: 1px solid var(--line); border-radius: 10px; max-height: 420px; overflow: auto; }
  .row { display: flex; gap: 10px; align-items: flex-start; padding: 8px 12px; border-bottom: 1px solid var(--line); }
  .row:last-child { border-bottom: 0; }
  .row.known { opacity: .55; }
  .row > input { margin-top: 10px; }
  .main { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 4px; }
  .line { display: flex; gap: 8px; }
  .name { flex: 1; min-width: 0; }
  .type { flex: 0 0 150px; }
  small { color: var(--muted); font-size: 11.5px; overflow-wrap: anywhere; }
  small b { color: var(--text); font-weight: 500; }
  .spacer { flex: 1; }
</style>
