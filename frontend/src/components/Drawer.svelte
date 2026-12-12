<script>
  import { t } from '../lib/i18n.svelte.js';
  import { statusText } from '../lib/status.js';

  let { node = null, status = null, onclose } = $props();

  function onkeydown(e) {
    if (e.key === 'Escape' && node) onclose?.();
  }
</script>

<svelte:window {onkeydown} />

<aside class="drawer" class:open={!!node} aria-hidden={!node}>
  {#if node}
    <button class="close" type="button" onclick={onclose} aria-label={t('drawer.close')}>×</button>
    <h2>{node.name}</h2>
    {#if node.meta}<div class="dsub">{node.meta}</div>{/if}
    <div class="row">
      <span class="k">{t('drawer.status')}</span>
      <span class="badge"><span class="dot {status?.state || 'pending'}"></span>{statusText(status)}</span>
    </div>
    <div class="row">
      <span class="k">{t('drawer.monitor')}</span>
      <span class="v">{t(`monitor.${node.monitor?.type || 'none'}`)}</span>
    </div>
    {#if node.address}
      <div class="row"><span class="k">{t('drawer.address')}</span><span class="v mono">{node.address}</span></div>
    {/if}
    {#each Object.entries(node.fields || {}) as [k, v] (k)}
      <div class="row"><span class="k">{k}</span><span class="v mono">{v}</span></div>
    {/each}
  {/if}
</aside>

<style>
  .drawer {
    position: fixed; top: 0; right: 0; height: 100%; width: min(330px, 100%); background: var(--panel2);
    border-left: 1px solid var(--line); transform: translateX(100%); transition: 0.22s; z-index: 50;
    padding: 20px; overflow: auto; box-shadow: -8px 0 30px rgba(0, 0, 0, 0.4); visibility: hidden;
  }
  .drawer.open { transform: translateX(0); visibility: visible; }
  .close { position: absolute; top: 10px; right: 12px; cursor: pointer; color: var(--muted); font-size: 22px; border: 0; background: none; }
  .close:hover { color: var(--text); }
  h2 { font-size: 16px; margin: 0 36px 2px 0; }
  .dsub { color: var(--muted); font-size: 12px; margin-bottom: 16px; }
  .row { display: flex; justify-content: space-between; gap: 12px; padding: 8px 0; border-bottom: 1px solid var(--line); font-size: 12.5px; }
  .k { color: var(--muted); }
  .v { text-align: right; }
  .mono { font-family: ui-monospace, Menlo, monospace; font-size: 11.5px; }
  .badge { display: inline-flex; align-items: center; gap: 6px; font-size: 12px; text-align: right; }
</style>
