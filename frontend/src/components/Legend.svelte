<script>
  import { t } from '../lib/i18n.svelte.js';
  import { LINK_ICONS } from '../lib/icons.js';

  const KINDS = ['cable', 'wifi', 'internet', 'tailscale'];
  const STATES = ['online', 'down', 'unknown', 'static'];
  let { refresh = 30 } = $props();
</script>

<div class="legend">
  <b>{t('legend.links')}:</b>
  {#each KINDS as k (k)}
    <span class="lg"><span class="ln {k}"></span><span class="licon k-{k}">{@html LINK_ICONS[k]}</span>{t(`link.${k}`)}</span>
  {/each}
  <span class="sep"></span>
  <b>{t('legend.status')}:</b>
  {#each STATES as s (s)}
    <span class="lg"><span class="dot {s}"></span>{t(`state.${s}`)}</span>
  {/each}
  <span class="hint">{t('app.footer', { seconds: refresh })}</span>
</div>

<style>
  .legend {
    display: flex; flex-wrap: wrap; gap: 8px 16px; padding: 10px 24px; border-bottom: 1px solid var(--line);
    font-size: 12px; color: var(--muted); align-items: center; background: var(--panel);
  }
  b { color: var(--text); font-weight: 600; margin-right: -8px; }
  .lg { display: inline-flex; align-items: center; gap: 6px; }
  /* how the map works: pushed to the right end, wraps under the legend on narrow screens */
  .hint { margin-left: auto; font-size: 11.5px; opacity: .85; }
  .sep { width: 1px; height: 14px; background: var(--line); }
  .ln { width: 26px; height: 0; border-top: 2.5px solid; display: inline-block; }
  .ln.cable { border-color: var(--cable); }
  .ln.wifi { border-color: var(--wifi); border-top-style: dashed; }
  .ln.internet { border-color: var(--net); border-top-style: dotted; border-top-width: 3px; }
  .ln.tailscale { border-color: var(--ts); border-top-style: dashed; }
</style>
