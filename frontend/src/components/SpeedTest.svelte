<script>
  import { t, has } from '../lib/i18n.svelte.js';
  import { formatMbit } from '../lib/linkspeed.js';
  import { runSpeedTest } from '../lib/speedtest.js';

  /** nameOf(id) → device name; ondone(result) after a stored result (to refresh the map) */
  let { nameOf = (id) => id, ondone = null } = $props();

  let busy = $state(false);
  let phase = $state('');
  let live = $state(null);
  let result = $state(null);
  let error = $state('');

  async function go() {
    busy = true;
    result = null;
    error = '';
    live = null;
    try {
      result = await runSpeedTest((p) => {
        phase = p.phase;
        live = p.mbit;
      });
      if (result.stored) ondone?.(result);
    } catch (e) {
      const code = e?.code || 'speedtest_failed';
      error = has(`reason.${code}`) ? t(`reason.${code}`, { seconds: e.retryAfter || '' }) : t('reason.speedtest_failed');
    } finally {
      busy = false;
      phase = '';
    }
  }
</script>

<div class="st">
  <button class="btn small" type="button" onclick={go} disabled={busy}>
    {busy ? t('speedtest.running') : t('speedtest.run')}</button>
  {#if busy}
    <span class="live" aria-live="polite">{t(`speedtest.phase_${phase || 'down'}`)}{live ? ` · ${formatMbit(live)}/s` : ''}</span>
  {/if}
  {#if result}
    <div class="res" aria-live="polite">
      <b>↓ {formatMbit(result.down_mbit) || '–'}/s · ↑ {formatMbit(result.up_mbit) || '–'}/s</b>
      <small>
        {#if result.local}{t('speedtest.local')}
        {:else if result.stored}{t('speedtest.stored', { name: nameOf(result.node) })}
        {:else}{t('speedtest.no_node')}{/if}
      </small>
    </div>
  {/if}
  {#if error}<div class="err">{error}</div>{/if}
  <small class="hint">{t('speedtest.hint')}</small>
</div>

<style>
  .st { display: flex; flex-direction: column; gap: 6px; align-items: flex-start; }
  .live { font-size: 12px; color: var(--muted); }
  .res { display: flex; flex-direction: column; gap: 2px; font-size: 12.5px; }
  .res small, .hint { color: var(--muted); font-size: 11.5px; line-height: 1.4; }
  .err { color: var(--red); font-size: 12px; }
</style>
