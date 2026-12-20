<script>
  // History of one node in the detail drawer: availability for 24 h / 7 d / 30 d and
  // the chart of latency (line) and state (strip) over the chosen range (HistoryChart).
  import { api } from '../lib/api.js';
  import { t, locale } from '../lib/i18n.svelte.js';
  import { RANGES, formatPct } from '../lib/history.js';
  import HistoryChart from './HistoryChart.svelte';

  let { nodeId } = $props();

  const REFRESH_MS = 60_000;

  let range = $state('24h');
  let data = $state(null);
  let failed = $state(false);

  $effect(() => {
    const id = nodeId;
    const r = range;
    let alive = true;
    data = null;
    failed = false;
    const load = () =>
      api.history(id, r).then(
        (d) => { if (alive) { data = d; failed = false; } },
        () => { if (alive && !data) failed = true; },
      );
    load();
    const timer = setInterval(load, REFRESH_MS);
    return () => { alive = false; clearInterval(timer); };
  });

  const hasData = $derived(!!data?.points?.length);
</script>

<section class="history">
  <div class="head">
    <span class="k">{t('history.title')}</span>
    <div class="ranges" role="group" aria-label={t('history.range')}>
      {#each RANGES as r (r)}
        <button type="button" class:active={range === r} aria-pressed={range === r} onclick={() => (range = r)}>
          {t(`history.range_${r}`)}</button>
      {/each}
    </div>
  </div>

  <div class="uptime" title={t('history.availability_hint')}>
    <span class="k">{t('history.availability')}</span>
    {#each RANGES as r (r)}
      <span class="u" class:active={range === r}>
        <small>{t(`history.range_${r}`)}</small>{formatPct(data?.uptime?.[r], locale())}
      </span>
    {/each}
  </div>

  {#if failed}
    <p class="note">{t('history.error')}</p>
  {:else if data && !hasData}
    <p class="note">{t('history.no_data')}</p>
  {:else if data}
    <HistoryChart {data} />
  {:else}
    <p class="note">…</p>
  {/if}
</section>

<style>
  .history { padding: 12px 0 4px; border-bottom: 1px solid var(--line); font-size: 12.5px; }
  .head { display: flex; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 8px; }
  .k { color: var(--muted); }
  .ranges { display: inline-flex; border: 1px solid var(--line); border-radius: 7px; overflow: hidden; }
  .ranges button {
    border: 0; background: none; color: var(--muted); font: inherit; font-size: 11.5px; padding: 3px 8px; cursor: pointer;
  }
  .ranges button + button { border-left: 1px solid var(--line); }
  .ranges button.active { background: var(--line); color: var(--text); }
  .uptime { display: flex; align-items: baseline; gap: 10px; margin-bottom: 8px; }
  .uptime .k { margin-right: auto; }
  .u { display: inline-flex; flex-direction: column; align-items: flex-end; color: var(--muted); font-variant-numeric: tabular-nums; }
  .u.active { color: var(--text); }
  .u small { font-size: 10px; color: var(--muted); }
  .note { color: var(--muted); font-size: 12px; margin: 4px 0 8px; }
</style>
