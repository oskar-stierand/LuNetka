<script>
  // One row of the device list (#/devices): state, icon and name (a link to the map
  // with the device's detail open), its history chart over the page's range, the
  // availability over that range and the latency now. The history loads only while
  // the row is on screen (or near it), through the page's request queue (`run`).
  import { api } from '../lib/api.js';
  import { t, locale } from '../lib/i18n.svelte.js';
  import { formatPct } from '../lib/history.js';
  import { NODE_ICONS } from '../lib/icons.js';
  import { stateOf } from '../lib/absence.js';
  import { addressNow } from '../lib/address.js';
  import { statusText } from '../lib/status.js';
  import HistoryChart from './HistoryChart.svelte';

  let { node, status = null, range, href, run } = $props();

  const REFRESH_MS = 60_000;
  const CHART_H = 26;

  let el = $state();
  let visible = $state(false);
  let data = $state(null);
  let failed = $state(false);
  let loaded = { key: '', at: 0 };

  $effect(() => {
    if (typeof IntersectionObserver === 'undefined') return void (visible = true);
    const io = new IntersectionObserver(([e]) => (visible = e.isIntersecting), { rootMargin: '300px 0px' });
    io.observe(el);
    return () => io.disconnect();
  });

  $effect(() => {
    if (!visible) return;
    const id = node.id;
    const r = range;
    const key = `${id}|${r}`;
    let alive = true;
    if (loaded.key !== key) {
      data = null;
      failed = false;
    }
    // a row that scrolled away before its turn asks nothing
    const load = () => run(() => (alive ? api.history(id, r) : null)).then(
      (d) => { if (alive && d) { data = d; failed = false; loaded = { key, at: Date.now() }; } },
      () => { if (alive && !data) failed = true; },
    );
    const age = loaded.key === key ? Date.now() - loaded.at : Infinity;
    let timer;
    const first = setTimeout(() => {
      load();
      timer = setInterval(load, REFRESH_MS);
    }, age >= REFRESH_MS ? 0 : REFRESH_MS - age);
    return () => { alive = false; clearTimeout(first); clearInterval(timer); };
  });

  const state = $derived(stateOf(status) || 'unknown');
  const ms = (v) => new Intl.NumberFormat(locale(), { maximumFractionDigits: 1 }).format(v);
</script>

<li class="row" bind:this={el}>
  <a class="who" {href} title={t('devices.open_map')}>
    <span class="dot {state}" title={statusText(status)}></span>
    <span class="ic" aria-hidden="true">{@html NODE_ICONS[node.type] || NODE_ICONS.other}</span>
    <span class="nm"><b>{node.name}</b>{#if node.address || node.meta}<small>{addressNow(node, status).address || node.meta}</small>{/if}</span>
  </a>
  <div class="chart">
    {#if failed}
      <p class="note">{t('history.error')}</p>
    {:else if data && !data.points?.length}
      <p class="note">{t('history.no_data')}</p>
    {:else if data}
      <HistoryChart {data} height={CHART_H} />
    {:else}
      <div class="ph" aria-hidden="true"></div>
    {/if}
  </div>
  <span class="pct" title={t('history.availability_hint')}>
    <small>{t('history.availability')}</small>{formatPct(data?.uptime?.[range], locale())}</span>
  <span class="now" class:down={state === 'down'} title={statusText(status)}>
    <small>{t('devices.col_now')}</small>{#if state === 'down'}{t('state.down')}{:else if state === 'absent'}{t('state.absent')}{:else if status?.latency_ms != null}{ms(status.latency_ms)} ms{:else}–{/if}</span>
</li>

<style>
  .row {
    display: grid; grid-template-columns: minmax(170px, 250px) minmax(0, 1fr) 108px 78px; gap: 6px 16px; align-items: center;
    padding: 8px 12px; background: var(--bg); border: 1px solid var(--line); border-radius: 8px;
  }
  .who { display: flex; align-items: center; gap: 8px; min-width: 0; color: var(--text); text-decoration: none; }
  .who:hover b { color: var(--accent); text-decoration: underline; }
  .ic { display: inline-flex; color: var(--muted); flex: none; }
  .ic :global(svg) { width: 18px; height: 18px; }
  .nm { display: flex; flex-direction: column; min-width: 0; }
  .nm b, .nm small { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .nm b { font-weight: 600; font-size: 13.5px; }
  .nm small { color: var(--muted); font-size: 11.5px; }
  .chart { min-width: 0; font-size: 12.5px; }
  .ph { height: 58px; } /* the chart's height: rows do not jump when it arrives */
  .note { color: var(--muted); font-size: 12px; margin: 0; min-height: 58px; display: flex; align-items: center; }
  .pct, .now { display: flex; flex-direction: column; align-items: flex-end; font-variant-numeric: tabular-nums; font-size: 13px; white-space: nowrap; }
  .pct small, .now small { display: none; color: var(--muted); font-size: 10px; }
  .now.down { color: var(--red); }

  /* phone: name and numbers on one line, the chart under them */
  @media (max-width: 760px) {
    .row { grid-template-columns: minmax(0, 1fr) auto auto; grid-template-areas: 'who pct now' 'chart chart chart'; gap: 6px 12px; padding: 8px 10px; }
    .who { grid-area: who; }
    .chart { grid-area: chart; }
    .pct { grid-area: pct; }
    .now { grid-area: now; }
    .pct small, .now small { display: block; }
  }
</style>
