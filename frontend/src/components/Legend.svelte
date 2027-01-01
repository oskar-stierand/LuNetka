<script>
  import { t } from '../lib/i18n.svelte.js';
  import { LINK_ICONS } from '../lib/icons.js';
  import { legendLooks } from '../lib/links.js';

  const STATES = ['online', 'down', 'unknown', 'absent', 'static'];
  /** newer: the newer version that is out ('' = none, or the visitor is not the admin);
      pangolin: the map has a Pangolin layer */
  let { refresh = 30, version = '', newer = '', pangolin = false } = $props();
  const looks = $derived(legendLooks(pangolin));

  // Folds into one line and back. The choice is kept per browser; until one is made
  // it starts folded, so the map gets the room. The map's height follows (TopologyMap watches the page).
  const KEY = 'lunetka.legend';
  function initial() {
    try {
      const saved = localStorage.getItem(KEY);
      if (saved === 'open' || saved === 'closed') return saved === 'open';
    } catch { /* storage blocked */ }
    return false;
  }
  let open = $state(initial());
  function toggle() {
    open = !open;
    try { localStorage.setItem(KEY, open ? 'open' : 'closed'); } catch { /* storage blocked */ }
  }
</script>

<div class="legend" class:closed={!open}>
  <button class="toggle" type="button" aria-expanded={open} aria-controls="legend-body" onclick={toggle}
    title={open ? t('legend.hide') : t('legend.show')}>
    <svg class="chev" viewBox="0 0 16 16" aria-hidden="true"><path d="M6 3.5 10.5 8 6 12.5" /></svg><b>{t('legend.title')}</b>
    {#if !open}
      <!-- folded: the same swatches without words, on one line -->
      <span class="mini" aria-hidden="true">
        {#each looks as k (k)}<span class="ln {k}"></span>{/each}
        <span class="sep"></span>
        {#each STATES as s (s)}<span class="dot {s}"></span>{/each}
      </span>
    {/if}
  </button>
  {#if open}
    <div class="body" id="legend-body">
      <b>{t('legend.links')}:</b>
      {#each looks as k (k)}
        <span class="lg"><span class="ln {k}"></span><span class="licon k-{k}">{@html LINK_ICONS[k]}</span>{t(`link.${k}`)}</span>
      {/each}
      <span class="sep"></span>
      <b>{t('legend.status')}:</b>
      {#each STATES as s (s)}
        <span class="lg"><span class="dot {s}"></span>{t(`state.${s}`)}</span>
      {/each}
      <span class="hint">{t('app.footer', { seconds: refresh })}</span>
    </div>
  {/if}
  <!-- always there, folded or not: which LuNetka this is -->
  {#if version}<span class="ver">LuNetka {version}{#if newer}
    <a class="up" href="#/settings/update" title={t('update.available', { version: newer, current: version })}
      aria-label={t('update.available', { version: newer, current: version })}><span class="dot"></span>⬆ {newer}</a>{/if}</span>{/if}
</div>

<style>
  .legend {
    display: flex; align-items: flex-start; gap: 8px 14px; padding: 8px 24px; border-bottom: 1px solid var(--line);
    font-size: 12px; color: var(--muted); background: var(--panel);
  }
  .toggle {
    display: inline-flex; align-items: center; gap: 6px; flex: none; min-height: 22px;
    background: none; border: 0; padding: 0; color: var(--muted); font: inherit; cursor: pointer;
  }
  .toggle:hover b, .toggle:focus-visible b { color: var(--accent); }
  .toggle:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; border-radius: 4px; }
  /* the disclosure arrow: as large as the text, drawn (a ▸ glyph is tiny in many fonts) */
  .chev { width: 15px; height: 15px; flex: none; fill: none; stroke: currentColor; stroke-width: 2;
    stroke-linecap: round; stroke-linejoin: round; transition: transform .15s; }
  .toggle:hover .chev, .toggle:focus-visible .chev { color: var(--accent); }
  .legend:not(.closed) .chev { transform: rotate(90deg); }
  .toggle b { color: var(--text); font-weight: 600; }
  /* folded: the whole line is the button; the swatches never wrap */
  .closed { padding-top: 6px; padding-bottom: 6px; }
  .closed .toggle { flex: 1; min-width: 0; }
  .mini { display: inline-flex; align-items: center; gap: 8px; min-width: 0; overflow: hidden; white-space: nowrap; }
  .mini .ln { width: 18px; }

  .body { display: flex; flex-wrap: wrap; gap: 8px 16px; align-items: center; flex: 1; min-width: 0; min-height: 22px; }
  .body b { color: var(--text); font-weight: 600; margin-right: -8px; }
  .lg { display: inline-flex; align-items: center; gap: 6px; }
  /* how the map works: pushed to the right end, wraps under the legend on narrow screens */
  .hint { margin-left: auto; font-size: 11.5px; opacity: .85; }
  .ver { flex: none; align-self: center; display: inline-flex; align-items: center; gap: 8px; white-space: nowrap;
    font-size: 11.5px; color: color-mix(in srgb, var(--muted) 75%, transparent); }
  /* a newer version is out: lit, and a click leads to where the update is described */
  .up { display: inline-flex; align-items: center; gap: 5px; padding: 1px 8px; border-radius: 999px; font-weight: 600;
    color: var(--accent); border: 1px solid color-mix(in srgb, var(--accent) 55%, transparent);
    background: color-mix(in srgb, var(--accent) 14%, transparent); text-decoration: none; }
  .up:hover, .up:focus-visible { background: color-mix(in srgb, var(--accent) 26%, transparent); }
  .up .dot { width: 6px; height: 6px; border-radius: 50%; background: var(--accent); box-shadow: 0 0 6px var(--accent); }
  .sep { width: 1px; height: 14px; background: var(--line); flex: none; }
  .ln { width: 26px; height: 0; border-top: 2.5px solid; display: inline-block; flex: none; }
  .ln.cable { border-color: var(--cable); }
  /* fiber: a double line, so it differs from copper without the color too */
  .ln.fiber { height: 5px; border-top-width: 1.5px; border-bottom: 1.5px solid; border-color: var(--fiber); box-sizing: border-box; }
  .ln.wifi { border-color: var(--wifi); border-top-style: dashed; }
  /* mesh: dash and dot, so it differs from Wi-Fi without the color too */
  .ln.mesh { height: 2.5px; border: 0; background: repeating-linear-gradient(90deg, var(--mesh) 0 9px, transparent 9px 12px, var(--mesh) 12px 14px, transparent 14px 17px); }
  .ln.internet { border-color: var(--net); border-top-style: dotted; border-top-width: 3px; }
  .ln.virtual { border-color: var(--virt); border-top: 2px dashed var(--virt); }
  .ln.pangolin { border-color: var(--pg); border-top-style: dashed; }
  .ln.tailscale { border-color: var(--ts); border-top-style: dashed; }
  @media (max-width: 760px) {
    .legend { padding-left: 14px; padding-right: 14px; }
  }
</style>
