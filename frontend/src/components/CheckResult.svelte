<script>
  import { statusText } from '../lib/status.js';
  /** result: a status object from /api/admin/check or integrations/test; busy: show spinner text */
  let { result = null, busy = false, busyText = '…' } = $props();
</script>

{#if busy}
  <span class="res muted">{busyText}</span>
{:else if result}
  <span class="res"><span class="dot {result.state}"></span>{statusText(result)}</span>
{/if}

<style>
  .res { display: inline-flex; align-items: center; gap: 6px; font-size: 12.5px; }
  .muted { color: var(--muted); }
</style>
