<script>
  // The history chart of one node (GET /api/history/{id}): latency as a line over the
  // range, the state as a strip below it, and a caption that follows the pointer.
  // Shared by the device drawer (NodeHistory.svelte) and the device list (#/devices).
  // Inline SVG; the geometry is lib/history.js.
  import { t, locale } from '../lib/i18n.svelte.js';
  import { bucketState, pointAt, sparkline } from '../lib/history.js';

  // data: the /api/history reply; height: the latency area in px (the strip is below it)
  let { data, height = 44 } = $props();

  const W = 290;
  const STRIP = 6;

  let hover = $state(null);
  $effect(() => {
    data; // new data (another node or range): the old pointer position means nothing
    hover = null;
  });

  const chart = $derived(sparkline(data, { width: W, height }));

  function when(ts) {
    const opts = data.range === '24h' ? { hour: '2-digit', minute: '2-digit' }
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

<!-- svelte-ignore a11y_no_static_element_interactions -->
<svg viewBox="0 0 {W} {height + STRIP + 2}" preserveAspectRatio="none" role="img" aria-label={t('history.chart')}
  style:height="{height + STRIP + 6}px" onpointermove={onmove} onpointerleave={() => (hover = null)}>
  <line class="base" x1="0" x2={W} y1={height - 0.5} y2={height - 0.5} />
  {#if chart.path}<path class="lat" d={chart.path} />{/if}
  {#each chart.dots as d (d.x)}<circle class="lat-dot" cx={d.x} cy={d.y} r="1.5" />{/each}
  {#each chart.bars as b (b.t)}
    <rect class="bar {b.state}" x={b.x} y={height + 2} width={b.w} height={STRIP} />
  {/each}
  {#if hover}
    {@const hx = ((hover.t - data.start + data.bucket_s / 2) / (data.end - data.start)) * W}
    <line class="cursor" x1={hx} x2={hx} y1="0" y2={height + STRIP + 2} />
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

<style>
  svg { display: block; width: 100%; touch-action: none; cursor: crosshair; }
  .base { stroke: var(--line); stroke-width: 1; vector-effect: non-scaling-stroke; }
  .lat { fill: none; stroke: var(--accent); stroke-width: 1.5; stroke-linejoin: round; vector-effect: non-scaling-stroke; }
  .lat-dot { fill: var(--accent); }
  .cursor { stroke: var(--muted); stroke-width: 1; stroke-dasharray: 2 2; vector-effect: non-scaling-stroke; }
  .bar.online { fill: var(--green); }
  .bar.down { fill: var(--red); }
  .bar.mixed { fill: var(--red); opacity: 0.55; }
  .bar.unknown { fill: var(--amber); }
  .caption { display: flex; justify-content: space-between; gap: 8px; color: var(--muted); font-size: 11.5px; margin-top: 4px; min-height: 16px; }
</style>
