<script>
  // Devices in the tailnet; the user picks which to add.
  // onadd(items) gets [{name, ip, type, os, online, self, hostname}].
  import { onMount } from 'svelte';
  import { api } from '../../lib/api.js';
  import { t } from '../../lib/i18n.svelte.js';
  import { statusText } from '../../lib/status.js';
  import { DEVICE_TYPES } from '../../lib/wizard.js';
  import { isKnown } from '../../lib/discover.js';

  let { known = new Set(), onadd } = $props();

  let loading = $state(true);
  let unavailable = $state('');
  let rows = $state([]);
  let addedMsg = $state('');

  async function load() {
    loading = true;
    unavailable = '';
    addedMsg = '';
    try {
      const res = await api.tailscaleDevices();
      if (!res.available) {
        unavailable = statusText({ reason: res.reason, params: res.params });
        rows = [];
      } else {
        rows = res.devices.map((d) => ({ ...d, added: false, pick: false }));
      }
    } catch {
      unavailable = t('app.api_error');
    } finally {
      loading = false;
    }
  }
  onMount(load);

  // `known` can change while the list is open (the wizard pairs devices above it)
  const isRowKnown = (r) => r.added || isKnown(known, r.ip, r.hostname, r.name);
  const picked = $derived(rows.filter((r) => r.pick && !isRowKnown(r)));

  function selectAllNew() {
    for (const r of rows) if (!isRowKnown(r) && r.ip) r.pick = true;
  }

  function add() {
    const items = $state.snapshot(picked).map(({ pick, added: _a, ...r }) => ({ ...r, name: r.name.trim() || r.ip }));
    onadd?.(items);
    for (const r of rows) if (r.pick) { r.pick = false; r.added = true; }
    addedMsg = t('discover.added', { count: items.length });
  }
</script>

<div class="ts">
  {#if loading}
    <p class="hint">{t('discover.ts_loading')}</p>
  {:else if unavailable}
    <p class="problems">{t('discover.ts_unavailable', { reason: unavailable })}</p>
    <button class="btn secondary small" type="button" onclick={load}>{t('discover.reload')}</button>
  {:else if !rows.length}
    <p class="hint">{t('discover.ts_none')}</p>
  {:else}
    <div class="list">
      {#each rows as r (r.hostname || r.name)}
        {@const known = isRowKnown(r)}
        <div class="row" class:known>
          <input type="checkbox" checked={r.pick && !known} onchange={(e) => (r.pick = e.currentTarget.checked)}
            disabled={known || !r.ip} aria-label={r.name} />
          <span class="dot" class:on={r.online} title={r.online ? 'online' : t('discover.offline')}></span>
          <div class="main">
            <div class="line">
              <input class="input name" bind:value={r.name} disabled={known} aria-label={t('common.name')} />
              <select class="input type" bind:value={r.type} disabled={known} aria-label={t('wizard.site.type')}>
                {#each DEVICE_TYPES as ty (ty)}<option value={ty}>{t(`node_type.${ty}`)}</option>{/each}
              </select>
            </div>
            <small><b>{r.ip}</b>{[r.os, r.self ? t('discover.this_device') : '', r.online ? '' : t('discover.offline')]
              .filter(Boolean).map((x) => ` · ${x}`).join('')}{#if known}{' · '}<em>{t('discover.known')}</em>{/if}</small>
          </div>
        </div>
      {/each}
    </div>
    <div class="actions">
      <button class="btn link" type="button" onclick={selectAllNew}>{t('discover.select_all')}</button>
      <button class="btn link" type="button" onclick={load}>{t('discover.reload')}</button>
      <span class="spacer"></span>
      {#if addedMsg}<span class="ok-msg">✓ {addedMsg}</span>{/if}
      <button class="btn" type="button" onclick={add} disabled={!picked.length}>{t('discover.add_selected', { count: picked.length })}</button>
    </div>
  {/if}
</div>

<style>
  .list { border: 1px solid var(--line); border-radius: 10px; max-height: 420px; overflow: auto; }
  .row { display: flex; gap: 10px; align-items: flex-start; padding: 8px 12px; border-bottom: 1px solid var(--line); }
  .row:last-child { border-bottom: 0; }
  .row.known { opacity: .55; }
  .row > input { margin-top: 10px; }
  .dot { width: 8px; height: 8px; border-radius: 50%; background: var(--muted); margin-top: 13px; flex: none; }
  .dot.on { background: var(--green); }
  .main { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 4px; }
  .line { display: flex; gap: 8px; }
  .name { flex: 1; min-width: 0; }
  .type { flex: 0 0 150px; }
  small { color: var(--muted); font-size: 11.5px; }
  small b { color: var(--text); font-weight: 500; }
  .spacer { flex: 1; }
</style>
