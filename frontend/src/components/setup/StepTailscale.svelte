<script>
  import { untrack } from 'svelte';
  import { api } from '../../lib/api.js';
  import { t } from '../../lib/i18n.svelte.js';
  import { key } from '../../lib/ids.js';
  import { DEVICE_TYPES } from '../../lib/wizard.js';
  import TestButton from '../TestButton.svelte';
  import TailscaleList from '../discover/TailscaleList.svelte';
  import { knownAddresses } from '../../lib/discover.js';
  import { applyPairs, matchText, pairCandidates, SURE_MATCH, unpair, wizardItems } from '../../lib/tailnet.js';

  // sites: the wizard's locations (from the scan), paired with the tailnet here
  let { tailscale = $bindable(), sites = $bindable() } = $props();

  function add() {
    tailscale.devices.push({ key: key(), name: '', type: 'laptop', address: '' });
  }

  // tailnet devices already on the map: added here, or paired with a scanned device
  const known = $derived(knownAddresses([...tailscale.devices, ...wizardItems(sites).map((x) => x.item)]));

  function addFound(items) {
    // drop the empty row the "Yes" button created
    tailscale.devices = tailscale.devices.filter((d) => d.name.trim() || d.address.trim());
    for (const f of items) tailscale.devices.push({ key: key(), name: f.name, type: f.type, address: f.ip });
  }

  // ---- pairing: scanned devices that are also in the tailnet (nothing is saved
  // until the last step; the user ticks which pairs are right)
  let pairs = $state([]); // [{key, match, peer, pick}]
  let pairing = $state(false);
  let pairedMsg = $state('');
  const items = $derived(new Map(wizardItems(sites).map((x) => [x.key, x])));
  const open = $derived(pairs.filter((p) => items.has(p.key) && !items.get(p.key).item.tailscale));
  const linked = $derived(wizardItems(sites).filter((x) => x.item.tailscale));
  const picked = $derived(open.filter((p) => p.pick));

  async function loadPairs() {
    const devices = pairCandidates($state.snapshot(sites));
    if (!devices.length) return;
    pairing = true;
    try {
      const res = await api.tailscalePair(devices);
      pairs = res.available ? res.pairs.map((p) => ({ ...p, pick: SURE_MATCH.has(p.match) })) : [];
    } catch {
      pairs = []; // the tailnet list below explains what is wrong with Tailscale
    } finally {
      pairing = false;
    }
  }

  // only switching Tailscale on asks again, not every edit of the sites
  $effect(() => {
    if (tailscale.enabled) untrack(loadPairs);
  });

  function connect() {
    const chosen = $state.snapshot(picked);
    applyPairs(sites, tailscale, chosen);
    pairedMsg = t('wizard.tailscale.paired', { count: chosen.length });
  }

  const label = (x) => `${x.item.name || x.item.address} (${x.item.address})`;
</script>

<div class="choices" role="radiogroup" aria-label={t('wizard.tailscale.question')}>
  <button type="button" class="choice" class:on={!tailscale.enabled} role="radio" aria-checked={!tailscale.enabled}
    onclick={() => (tailscale.enabled = false)}>{t('common.no')}</button>
  <button type="button" class="choice" class:on={tailscale.enabled} role="radio" aria-checked={tailscale.enabled}
    onclick={() => (tailscale.enabled = true)}>{t('common.yes')}</button>
</div>

{#if tailscale.enabled}
  {#if pairing}
    <p class="hint">{t('wizard.tailscale.pairing')}</p>
  {:else if open.length || linked.length}
    <div class="box pair">
      <b>{t('wizard.tailscale.pair_title')}</b>
      <p class="hint">{t('wizard.tailscale.pair_hint')}</p>
      {#each linked as x (x.key)}
        <div class="item done">
          <span class="nm"><b>{label(x)}</b>
            <small>✓ {t('wizard.tailscale.paired_with', { ip: x.item.tailscale })}</small></span>
          <button class="btn link small" type="button" onclick={() => unpair(sites, x.key)}>{t('wizard.tailscale.unpair')}</button>
        </div>
      {/each}
      {#each open as p (p.key)}
        {@const x = items.get(p.key)}
        <label class="item">
          <input type="checkbox" bind:checked={p.pick} />
          <span class="nm"><b>{label(x)}</b>
            <small>{t(matchText(p.match), { peer: p.peer.name, ip: p.peer.ip })}{#if sites.length > 1} · {x.site.name}{/if}</small></span>
        </label>
      {/each}
      {#if open.length}
        <div class="actions">
          <span class="spacer"></span>
          {#if pairedMsg}<span class="ok-msg">✓ {pairedMsg}</span>{/if}
          <button class="btn" type="button" onclick={connect} disabled={!picked.length}>
            {t('wizard.tailscale.pair_selected', { count: picked.length })}</button>
        </div>
      {:else if pairedMsg}
        <p class="ok-msg">✓ {pairedMsg}</p>
      {/if}
    </div>
  {/if}

  <h3>{t('wizard.tailscale.only_title')}</h3>
  <div class="box"><TailscaleList {known} onadd={addFound} /></div>
  <p class="hint">{t('wizard.tailscale.devices_hint')}</p>
  {#each tailscale.devices as d, i (d.key)}
    <div class="box">
      <div class="grid3">
        <label class="field"><span>{t('common.name')}</span><input class="input" bind:value={d.name} /></label>
        <label class="field"><span>{t('wizard.site.type')}</span>
          <select class="input" bind:value={d.type}>
            {#each DEVICE_TYPES as ty (ty)}<option value={ty}>{t(`node_type.${ty}`)}</option>{/each}
          </select></label>
        <label class="field"><span>{t('wizard.tailscale.address')}</span>
          <input class="input" bind:value={d.address} placeholder="100.x.y.z" /></label>
      </div>
      <div class="row">
        <TestButton node={{ name: d.name || 'test', address: d.address, monitor: { type: 'tailscale' } }} disabled={!d.address.trim()} />
        <button class="btn link" type="button" onclick={() => tailscale.devices.splice(i, 1)}>{t('common.remove')}</button>
      </div>
    </div>
  {/each}
  <button class="btn secondary small" type="button" onclick={add}>+ {t('wizard.site.add_device')}</button>
{/if}

<style>
  .row { display: flex; justify-content: space-between; align-items: center; gap: 12px; }
  .pair .item { display: flex; gap: 10px; align-items: flex-start; padding: 8px 0; border-top: 1px solid var(--line); cursor: pointer; }
  .pair .item.done { cursor: default; align-items: center; }
  .pair .item input { margin-top: 3px; }
  .nm { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 2px; }
  .nm small { color: var(--muted); font-size: 12px; }
  .actions { display: flex; align-items: center; gap: 10px; margin-top: 8px; }
  .spacer { flex: 1; }
</style>
