<script>
  // What a `unifi` check knows about the device, in the detail drawer: model,
  // firmware, how long it has been running and its last reboot (boot time from
  // the uptime; how long it ran before, when the history recorded that reboot).
  import { api } from '../lib/api.js';
  import { t, locale } from '../lib/i18n.svelte.js';
  import { firmwareVersion, humanUptime, lastReboot, modelText } from '../lib/unifi.js';

  let { nodeId, status = null } = $props();

  // the online reply's data; kept while the device is down, so the drawer still says what it is
  let known = $state(null);
  $effect(() => {
    nodeId;
    known = null;
  });
  $effect(() => {
    if (status?.reason === 'unifi_up' && status.params) known = { ...status.params, updated: status.updated };
  });

  // the recorded last reboot (history); refreshed when a new reboot shows up
  let recorded = $state(null);
  const rebootAt = $derived(status?.reboot?.at ?? null); // changes only when a reboot is found
  $effect(() => {
    const id = nodeId;
    rebootAt; // a reboot found in this cycle: read it again
    let alive = true;
    api.history(id, '24h').then((d) => { if (alive) recorded = d.last_reboot || null; }, () => {});
    return () => { alive = false; };
  });

  const online = $derived(status?.reason === 'unifi_up');
  const reboot = $derived(lastReboot(online ? known?.uptime : undefined, known?.updated, recorded));
  const when = (ts) => new Intl.DateTimeFormat(locale(), { dateStyle: 'medium', timeStyle: 'short' }).format(new Date(ts * 1000));
</script>

{#if known || recorded}
  {#if modelText(known)}
    <div class="row"><span class="k">{t('drawer.model')}</span><span class="v">{modelText(known)}</span></div>
  {/if}
  {#if known?.firmware}
    <div class="row"><span class="k">{t('drawer.firmware')}</span>
      <span class="v" title={known.firmware}>{firmwareVersion(known.firmware)}</span></div>
  {/if}
  {#if online && known?.uptime != null}
    <div class="row"><span class="k">{t('drawer.uptime')}</span><span class="v">{humanUptime(known.uptime, locale())}</span></div>
  {/if}
  {#if reboot}
    <div class="row"><span class="k">{t('drawer.last_reboot')}</span>
      <span class="v">{when(reboot.at)}{#if reboot.previous_uptime != null}<small>{t('drawer.reboot_ran', { duration: humanUptime(reboot.previous_uptime, locale()) })}</small>{/if}</span></div>
  {/if}
{/if}

<style>
  .row { display: flex; justify-content: space-between; gap: 12px; padding: 8px 0; border-bottom: 1px solid var(--line); font-size: 12.5px; }
  .k { color: var(--muted); }
  .v { text-align: right; }
  small { display: block; color: var(--muted); font-size: 11px; }
</style>
