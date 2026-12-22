<script>
  import { onDestroy } from 'svelte';
  import { api, ApiError } from '../lib/api.js';
  import { t, locale } from '../lib/i18n.svelte.js';
  import { issueText } from '../lib/status.js';
  import { ago } from '../lib/linkspeed.js';
  import { appName, certWarning, monitorFor, portLines, portUrl, progress } from '../lib/ports.js';

  /** Open-port scan of one device (admin only; backend/portscan.py).
   *  onmonitor(nodeId, monitor): open the device editor with this check filled in. */
  let { node, onmonitor = null } = $props();

  let job = $state(null); // the backend's view: running scan, or the last stored one
  let error = $state('');
  let timer = null;
  const host = $derived(node.address || node.tailscale || job?.target || '');
  // what to list: a finished scan, or the previous one while a new one runs / after it stopped
  const shown = $derived(job?.state === 'done' ? job : job?.last || null);
  const running = $derived(job?.state === 'running');
  const isNew = (port) => job?.state === 'done' && job.new?.includes(port);

  function stopPolling() {
    clearTimeout(timer);
    timer = null;
  }

  async function load(id) {
    try {
      const res = await api.ports(id);
      if (id !== node.id) return; // the drawer moved on to another device
      job = res;
      stopPolling();
      if (res.state === 'running') timer = setTimeout(() => load(id), 1000);
    } catch (e) {
      if (id !== node.id) return;
      error = e instanceof ApiError && e.issues.length ? issueText(e.issues[0]) : t('app.api_error');
      // one failed poll must not leave the scan "running" for good
      stopPolling();
      if (job?.state === 'running') timer = setTimeout(() => load(id), 3000);
    }
  }

  $effect(() => {
    const id = node.id;
    job = null;
    error = '';
    stopPolling();
    load(id);
    return stopPolling;
  });
  onDestroy(stopPolling);

  async function start(mode) {
    error = '';
    try {
      job = await api.scanPorts(node.id, mode);
      timer = setTimeout(() => load(node.id), 700);
    } catch (e) {
      error = e instanceof ApiError && e.issues.length ? issueText(e.issues[0]) : t('app.api_error');
    }
  }

  async function stop() {
    stopPolling();
    try {
      job = await api.stopPorts(node.id);
    } catch {
      load(node.id);
    }
  }

  function certText(tls) {
    const bits = [tls.subject, tls.issuer && tls.issuer !== tls.subject ? tls.issuer : null].filter(Boolean);
    if (tls.self_signed) bits.push(t('ports.cert_self_signed'));
    const warn = certWarning(tls);
    if (tls.expires) bits.push(t(warn === 'expired' ? 'ports.cert_expired' : 'ports.cert_until', { date: tls.expires }));
    return bits.join(' · ');
  }
</script>

<section class="ports">
  <h3>{t('ports.title')}</h3>
  {#if running}
    <div class="prog"><div class="bar" style:width="{progress(job)}%"></div></div>
    <div class="status">
      <span>{job.phase === 'identify' ? t('ports.identifying', { done: job.done, total: job.total })
        : t('ports.scanning', { done: job.done.toLocaleString(locale()), total: job.total.toLocaleString(locale()) })}</span>
      <button class="btn small secondary" type="button" onclick={stop}>{t('ports.stop')}</button>
    </div>
  {:else}
    <div class="actions">
      <button class="btn small" type="button" onclick={() => start('common')}>{t('ports.scan_common')}</button>
      <button class="btn small secondary" type="button" onclick={() => start('full')} title={t('ports.full_hint')}>
        {t('ports.scan_full')}</button>
    </div>
    <small class="hint">{t('ports.note')}</small>
  {/if}
  {#if error}<p class="note err">{error}</p>{/if}
  {#if job?.state === 'cancelled'}<p class="note">{t('ports.cancelled')}</p>{/if}
  {#if job?.state === 'error'}<p class="note err">{issueText({ code: job.error, params: {} })}</p>{/if}

  {#if shown}
    <p class="summary">
      {t('ports.summary', { count: shown.ports.length, when: ago(shown.at, locale()) })} ·
      {t(`ports.mode_${shown.mode}`)} · <span class="mono">{shown.target}</span>
    </p>
    {#if !shown.ports.length}<p class="note">{t('ports.none')}</p>{/if}
    <ul>
      {#each shown.ports as p (p.port)}
        {@const url = portUrl(host, p)}
        {@const warn = certWarning(p.tls)}
        <li class:fresh={isNew(p.port)}>
          <div class="head">
            <span class="num mono">{p.port}</span>
            <span class="svc">{p.service || '?'}</span>
            {#if p.app}<span class="app">{appName(p.app)}</span>{/if}
            {#if isNew(p.port)}<span class="tag">{t('ports.new')}</span>{/if}
            <span class="grow"></span>
            {#if url}<a class="btn link small" href={url} target="_blank" rel="noopener noreferrer">{t('ports.open')} ↗</a>{/if}
            {#if onmonitor}
              <button class="btn link small" type="button" title={t('ports.monitor_hint')}
                onclick={() => onmonitor(node.id, monitorFor(node.address || host, p))}>{t('ports.monitor')}</button>
            {/if}
          </div>
          {#each portLines(p) as line, i (i)}<div class="line">{line}</div>{/each}
          {#if p.tls}<div class="line cert" class:warn>🔒 {certText(p.tls)}{warn === 'soon' ? ` · ${t('ports.cert_soon')}` : ''}</div>{/if}
        </li>
      {/each}
    </ul>
    {#if job?.state === 'done' && job.closed?.length}
      <p class="note">{t('ports.closed', { ports: job.closed.join(', ') })}</p>
    {/if}
  {:else if job?.state === 'none'}
    <p class="note">{t('ports.never')}</p>
  {/if}
</section>

<style>
  .ports { margin-top: 18px; }
  h3 { font-size: 12.5px; margin: 0 0 8px; color: var(--muted); font-weight: 600; text-transform: uppercase; letter-spacing: 0.4px; }
  .actions { display: flex; gap: 8px; flex-wrap: wrap; margin-bottom: 6px; }
  .hint, .note { color: var(--muted); font-size: 11.5px; line-height: 1.4; }
  .note { margin: 8px 0 0; }
  .note.err { color: var(--red); }
  .prog { height: 4px; background: var(--line); border-radius: 2px; overflow: hidden; }
  .bar { height: 100%; background: var(--accent); transition: width 0.4s; }
  .status { display: flex; justify-content: space-between; align-items: center; gap: 8px; font-size: 12px; margin-top: 8px; }
  .summary { font-size: 12px; margin: 12px 0 4px; color: var(--muted); }
  ul { list-style: none; margin: 0; padding: 0; }
  li { padding: 7px 0; border-bottom: 1px solid var(--line); font-size: 12.5px; }
  li.fresh { background: rgba(210, 153, 34, 0.08); }
  .head { display: flex; align-items: baseline; gap: 6px; flex-wrap: wrap; }
  .num { font-weight: 600; min-width: 42px; }
  .svc { color: var(--muted); }
  .app { color: var(--green); font-weight: 600; }
  .tag { font-size: 10.5px; color: var(--amber); border: 1px solid var(--amber); border-radius: 6px; padding: 0 5px; }
  .grow { flex: 1; }
  .line { color: var(--muted); font-size: 11.5px; margin-left: 48px; overflow-wrap: anywhere; }
  .cert.warn { color: var(--amber); }
  .mono { font-family: ui-monospace, Menlo, monospace; font-size: 11.5px; }
</style>
