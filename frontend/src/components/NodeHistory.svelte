<script>
  // History of one node in the detail drawer: availability for 24 h / 7 d / 30 d and a
  // sparkline of latency (line) and state (strip) over the chosen range. Inline SVG.
  import { api } from '../lib/api.js';
  import { t, locale } from '../lib/i18n.svelte.js';
  import { RANGES, bucketState, formatPct, pointAt, sparkline } from '../lib/history.js';

  let { nodeId } = $props();

  const W = 290;
  const H = 44; // latency area; the state strip sits below it
  const STRIP = 6;
  const REFRESH_MS = 60_000;

  let range = $state('24h');
  let data = $state(null);
  let failed = $state(false);
  let hover = $state(null);

  $effect(() => {
    const id = nodeId;
    const r = range;
    let alive = true;
    data = null;
    failed = false;
    hover = null;
    const load = () =>
      api.history(id, r).then(
        (d) => { if (alive) { data = d; failed = false; } },
        () => { if (alive && !data) failed = true; },
      );
    load();
    const timer = setInterval(load, REFRESH_MS);
    return () => { alive = false; clearInterval(timer); };
  });

  const chart = $derived(sparkline(data, { width: W, height: H }));
  const hasData = $derived(!!data?.points?.length);

  function when(ts) {
    const opts = range === '24h' ? { hour: '2-digit', minute: '2-digit' }
      : { day: 'numeric', month: 'numeric', hour: '2-digit', minute: '2-digit' };
    return new Intl.DateTimeFormat(locale(), opts).format(new Date(ts * 1000));
  }

  function onmove(e) {
    const box = e.currentTarget.getBoundingClientRect();
    hover = box.width ? pointAt(data, ((e.clientX - box.left) / box.width) * W, W) : null;
  }

  const stateLabel = (s) => (s === 'mixed' ? t('history.mixed') : t(`state.${s}`));
  const ms = (v) => new Intl.NumberFormat(locale(), { maximumFractionDigits: 1 }).format(v);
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
    <!-- svelte-ignore a11y_no_static_element_interactions -->
    <svg viewBox="0 0 {W} {H + STRIP + 2}" preserveAspectRatio="none" role="img" aria-label={t('history.chart')}
      onpointermove={onmove} onpointerleave={() => (hover = null)}>
      <line class="base" x1="0" x2={W} y1={H - 0.5} y2={H - 0.5} />
      {#if chart.path}<path class="lat" d={chart.path} />{/if}
      {#each chart.dots as d (d.x)}<circle class="lat-dot" cx={d.x} cy={d.y} r="1.5" />{/each}
      {#each chart.bars as b (b.t)}
        <rect class="bar {b.state}" x={b.x} y={H + 2} width={b.w} height={STRIP} />
      {/each}
      {#if hover}
        {@const hx = ((hover.t - data.start + data.bucket_s / 2) / (data.end - data.start)) * W}
        <line class="cursor" x1={hx} x2={hx} y1="0" y2={H + STRIP + 2} />
      {/if}
    </svg>
    <div class="caption">
      {#if hover}
        <span>{when(hover.t)}</span>
        <span>{stateLabel(bucketState(hover))}{#if hover.lat != null} · {ms(hover.lat)} ms{/if}</span>
      {:else if data.latency.avg != null}
        <span>{t('history.latency', { avg: ms(data.latency.avg), max: ms(data.latency.max) })}</span>
      {:else}
        <span>{t('history.no_latency')}</span>
      {/if}
    </div>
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
  svg { display: block; width: 100%; height: 56px; touch-action: none; cursor: crosshair; }
  .base { stroke: var(--line); stroke-width: 1; vector-effect: non-scaling-stroke; }
  .lat { fill: none; stroke: var(--accent); stroke-width: 1.5; stroke-linejoin: round; vector-effect: non-scaling-stroke; }
  .lat-dot { fill: var(--accent); }
  .cursor { stroke: var(--muted); stroke-width: 1; stroke-dasharray: 2 2; vector-effect: non-scaling-stroke; }
  .bar.online { fill: var(--green); }
  .bar.down { fill: var(--red); }
  .bar.mixed { fill: var(--red); opacity: 0.55; }
  .bar.unknown { fill: var(--amber); }
  .caption { display: flex; justify-content: space-between; gap: 8px; color: var(--muted); font-size: 11.5px; margin-top: 4px; min-height: 16px; }
  .note { color: var(--muted); font-size: 12px; margin: 4px 0 8px; }
</style>
