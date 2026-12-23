<script>
  // The detail drawer's box about a device's IP address (backend/addresses.py): it was
  // found at a new address (Update / Dismiss), or another device answers at its address
  // ("It is this device" when only its MAC changed).
  import { t } from '../lib/i18n.svelte.js';
  import { formatMac } from '../lib/mac.js';
  import { offerOf } from '../lib/address.js';

  /** onanswer(id, body): save the answer (App); null = not logged in. Rejects with {key}. */
  let { node, status = null, onanswer = null } = $props();

  const offer = $derived(offerOf(status));
  const other = $derived(offer ? null : status?.address?.other || null);
  let busy = $state(false);
  let error = $state('');

  async function answer(body) {
    busy = true;
    error = '';
    try {
      await onanswer(node.id, body);
    } catch (e) {
      error = t(e?.key || 'address.failed');
    } finally {
      busy = false;
    }
  }
</script>

{#if offer || other}
  <section class="addr" role="status">
    <b><span aria-hidden="true">!</span> {t(offer ? 'address.moved_title' : 'address.other_title')}</b>
    {#if offer}
      <p>{t('address.moved', { from: node.address, to: offer })}</p>
      <p class="hint">{t('address.moved_hint')}</p>
    {:else}
      <p>{t('address.other', { address: status.address.current || node.address,
        mac: formatMac(other.mac) + (other.vendor ? ` (${other.vendor})` : '') })}</p>
      <p class="hint">{t('address.other_hint')}</p>
    {/if}
    {#if onanswer}
      <div class="acts">
        {#if offer}
          <button class="btn small" type="button" disabled={busy} onclick={() => answer({ action: 'accept', address: offer })}>{t('address.update')}</button>
          <button class="btn secondary small" type="button" disabled={busy} onclick={() => answer({ action: 'dismiss', address: offer })}>{t('address.dismiss')}</button>
        {:else}
          <button class="btn secondary small" type="button" disabled={busy} onclick={() => answer({ action: 'adopt', mac: other.mac })}>{t('address.adopt')}</button>
        {/if}
      </div>
    {:else}
      <p class="hint">{t('address.login')}</p>
    {/if}
  </section>
{/if}
{#if error}<p class="err" role="alert">{error}</p>{/if}

<style>
  .addr { margin: 12px 0; padding: 10px 12px; border: 1px solid var(--line); border-left: 3px solid var(--amber);
    border-radius: 8px; background: var(--bg); font-size: 13px; }
  .addr b span { color: var(--amber); }
  p { margin: 4px 0; line-height: 1.5; overflow-wrap: anywhere; }
  .hint { color: var(--muted); font-size: 12px; }
  .acts { display: flex; gap: 8px; flex-wrap: wrap; margin-top: 8px; }
  .err { color: var(--red); font-size: 12.5px; }
</style>
