<script>
  // "Keep it on the map?" for a device long out of the network: Keep / Remove, the
  // second one after a confirmation. Used in the device detail and in the change log.
  import { t } from '../lib/i18n.svelte.js';

  /** onanswer(id, body): save the answer (App); rejects with {key} */
  let { nodeId, onanswer } = $props();
  let busy = $state(false);
  let sure = $state(false);
  let error = $state('');

  async function answer(action) {
    busy = true;
    error = '';
    try {
      await onanswer(nodeId, { action });
    } catch (e) {
      error = t(e?.key || 'absence.failed');
    } finally {
      busy = false;
    }
  }
</script>

<div class="acts">
  {#if sure}
    <span class="q">{t('absence.sure')}</span>
    <button class="btn danger small" type="button" disabled={busy} onclick={() => answer('remove')}>{t('absence.remove')}</button>
    <button class="btn secondary small" type="button" disabled={busy} onclick={() => (sure = false)}>{t('common.cancel')}</button>
  {:else}
    <button class="btn small" type="button" disabled={busy} onclick={() => answer('keep')}>{t('absence.keep')}</button>
    <button class="btn secondary small" type="button" disabled={busy} onclick={() => (sure = true)}>{t('absence.remove')}</button>
  {/if}
</div>
{#if error}<p class="err" role="alert">{error}</p>{/if}

<style>
  .acts { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; margin-top: 8px; }
  .q { font-size: 12.5px; flex-basis: 100%; }
  .err { color: var(--red); font-size: 12.5px; margin: 4px 0 0; }
</style>
