<script>
  // Settings → Devices → "Find devices": LAN scan or Tailscale list, added to the draft.
  import { t } from '../../lib/i18n.svelte.js';
  import { siteOf } from '../../lib/editing.js';
  import { knownAddresses, lanNodes, tailscaleAdditions } from '../../lib/discover.js';
  import LanScan from '../discover/LanScan.svelte';
  import TailscaleList from '../discover/TailscaleList.svelte';

  let { draft = $bindable(), onchange } = $props();

  let source = $state('lan');
  const hubs = $derived(draft.nodes.filter((n) => ['router', 'switch', 'ap', 'hub'].includes(n.type)));
  let parent = $state(draft.nodes.find((n) => n.type === 'router')?.id || draft.nodes[0]?.id || '');
  const known = $derived(knownAddresses(draft.nodes));
  const routers = $derived(draft.nodes.filter((n) => n.type === 'router' && n.address).map((n) => n.address));
  const gateway = $derived.by(() => {
    const p = draft.nodes.find((n) => n.id === parent);
    return p?.type === 'router' ? p.address || '' : '';
  });
  const siteName = (id) => draft.sites.find((s) => s.id === siteOf(draft.nodes, id))?.name || '';
  const hasTailnet = $derived(draft.nodes.some((n) => n.type === 'tailscale'));

  function addLan(items) {
    draft.nodes.push(...lanNodes(items, parent, draft.nodes.map((n) => n.id)));
    onchange?.();
  }

  function addTailscale(items) {
    const add = tailscaleAdditions(items, $state.snapshot(draft), { tailscale: 'Tailscale' });
    draft.sites.push(...add.sites);
    draft.nodes.push(...add.nodes);
    onchange?.();
  }
</script>

<div class="box">
  <div class="choices" role="tablist">
    <button type="button" class="choice" class:on={source === 'lan'} role="tab" aria-selected={source === 'lan'}
      onclick={() => (source = 'lan')}>{t('discover.lan')}</button>
    <button type="button" class="choice" class:on={source === 'tailscale'} role="tab" aria-selected={source === 'tailscale'}
      onclick={() => (source = 'tailscale')}>{t('discover.tailscale')}</button>
  </div>

  {#if source === 'lan'}
    <label class="field"><span>{t('discover.connect_to')}</span>
      <select class="input" bind:value={parent}>
        {#each hubs.length ? hubs : draft.nodes as n (n.id)}
          <option value={n.id}>{n.name}{siteName(n.id) ? ` — ${siteName(n.id)}` : ''}</option>
        {/each}
      </select></label>
    {#key parent}
      <LanScan seeds={gateway ? [gateway, ...routers] : routers} {gateway} {known} onadd={addLan} />
    {/key}
  {:else}
    {#if !hasTailnet}<p class="hint">{t('discover.new_site_tailscale')}</p>{/if}
    <TailscaleList {known} onadd={addTailscale} />
  {/if}
</div>
