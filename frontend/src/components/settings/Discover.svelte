<script>
  // Settings → Devices → "Find devices": LAN scan, client lists or Tailscale list,
  // reviewed device by device and added to the draft (saved only with Save).
  import { t } from '../../lib/i18n.svelte.js';
  import { defaultParent, siteOf } from '../../lib/editing.js';
  import { onMount } from 'svelte';
  import { api } from '../../lib/api.js';
  import { confirmedNodes, knownAddresses, mappedRouter, scanSiteNodes, tailscaleAdditions } from '../../lib/discover.js';
  import { withAddress } from '../../lib/address.js';
  import ClientList from '../discover/ClientList.svelte';
  import LanScan from '../discover/LanScan.svelte';
  import { siteSubnets } from '../../lib/sites.js';
  import TailscaleList from '../discover/TailscaleList.svelte';

  // site: location to search for (from the map) — picks its router as parent,
  // or the Tailscale list for a Tailscale location
  // start: the first tab ('clients': opened from a new device in the change log)
  let { draft = $bindable(), site = null, start = null, onchange } = $props();

  const tsSite = site && draft.nodes.some((n) => n.type === 'tailscale' && siteOf(draft.nodes, n.id) === site);
  // a location with nothing in it yet: the scan proposes its whole tree
  // (internet → router → devices) instead of adding devices under a parent
  const emptySite = site && !draft.nodes.some((n) => siteOf(draft.nodes, n.id) === site);
  let source = $state(tsSite ? 'tailscale' : start === 'clients' ? 'clients' : 'lan');
  // things devices usually hang off; the current choice is always listed
  const HUB_TYPES = ['router', 'modem5g', 'switch', 'ap', 'hub'];
  const hubs = $derived(draft.nodes.filter((n) => HUB_TYPES.includes(n.type) || n.hub || n.id === parent));
  let parent = $state((site && defaultParent(draft.nodes, site)) || draft.nodes.find((n) => n.type === 'router')?.id || draft.nodes[0]?.id || '');
  const known = $derived(knownAddresses(draft.nodes));
  const routers = $derived(draft.nodes.filter((n) => n.type === 'router' && n.address).map((n) => n.address));
  const gateway = $derived.by(() => {
    const p = draft.nodes.find((n) => n.id === parent);
    return p?.type === 'router' || p?.type === 'modem5g' ? p.address || '' : '';
  });
  // the network to search first: the chosen parent's /24, else the location's own
  // (Settings → a location card → "Find devices here"), else what the server suggests
  const prefer = $derived.by(() => {
    const p = draft.nodes.find((n) => n.id === parent);
    const mine = p?.address?.match(/^(\d+\.\d+\.\d+)\.\d+$/);
    const nets = siteSubnets(draft.nodes, siteOf(draft.nodes, parent) || site);
    if (mine && nets.includes(`${mine[1]}.0/24`)) return `${mine[1]}.0/24`;
    return (site && siteSubnets(draft.nodes, site)[0]) || nets[0] || '';
  });
  const siteName = (id) => draft.sites.find((s) => s.id === siteOf(draft.nodes, id))?.name || '';
  const hasTailnet = $derived(draft.nodes.some((n) => n.type === 'tailscale'));

  // the searched network may already be on the map (its router is there):
  // then new devices join that location instead of a second copy of the network
  let mapped = $state(null); // router node already on the map
  function scanned(results) {
    mapped = mappedRouter(results, draft.nodes);
  }

  // client lists: how many devices they know that are not on the map yet
  let clientsNew = $state(null);
  onMount(async () => {
    try {
      const res = await api.discoverClients(false);
      clientsNew = res.sources.length ? res.new : null;
    } catch { /* optional */ }
  });

  function addSiteTree(items) {
    if (mapped) {
      draft.nodes.push(...confirmedNodes(items, draft.nodes.map((n) => n.id), mapped.id, $state.snapshot(draft.nodes)));
    } else {
      draft.nodes.push(...scanSiteNodes(items, site, draft.nodes.map((n) => n.id),
        { internet: t('wizard.defaults.internet'), router: t('wizard.defaults.router') }));
    }
    onchange?.();
  }

  function addLan(items) {
    draft.nodes.push(...confirmedNodes(items, draft.nodes.map((n) => n.id), parent, $state.snapshot(draft.nodes)));
    onchange?.();
  }

  // a device on the map found at another address: changed in the draft, like everything here
  function updateAddress(id, address) {
    const i = draft.nodes.findIndex((n) => n.id === id);
    if (i < 0) return;
    draft.nodes[i] = withAddress($state.snapshot(draft.nodes[i]), address);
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
    <button type="button" class="choice" class:on={source === 'clients'} role="tab" aria-selected={source === 'clients'}
      onclick={() => (source = 'clients')}>{t('discover.clients')}{#if clientsNew}{' '}<span class="badge">{t('discover.clients_new', { count: clientsNew })}</span>{/if}</button>
    <button type="button" class="choice" class:on={source === 'tailscale'} role="tab" aria-selected={source === 'tailscale'}
      onclick={() => (source = 'tailscale')}>{t('discover.tailscale')}</button>
  </div>

  {#if source === 'lan' && emptySite}
    <p class="hint">{t('discover.site_scan_hint', { site: draft.sites.find((x) => x.id === site)?.name || '' })}</p>
    {#if mapped}
      <p class="warn">{t('discover.network_mapped', { router: mapped.name, site: siteName(mapped.id) })}</p>
    {/if}
    <LanScan {known} onadd={addSiteTree} onaddress={updateAddress} onscanned={scanned} nodes={draft.nodes}
      addLabel={mapped ? 'discover.add_confirmed' : 'discover.add_as_site'} />
  {:else if source === 'lan' || source === 'clients'}
    <label class="field"><span>{t('discover.connect_to')}</span>
      <select class="input" bind:value={parent}>
        {#each hubs.length ? hubs : draft.nodes as n (n.id)}
          <option value={n.id}>{n.name}{siteName(n.id) ? ` — ${siteName(n.id)}` : ''}</option>
        {/each}
      </select></label>
    <p class="hint">{t('discover.connect_to_hint')}</p>
    {#if source === 'clients'}
      <ClientList {known} nodes={draft.nodes} fallback={`node:${parent}`} onadd={addLan} onaddress={updateAddress} oncount={(n) => (clientsNew = n)} />
    {:else}
      {#key parent}
        <LanScan seeds={gateway ? [gateway, ...routers] : routers} {gateway} {known} {prefer} nodes={draft.nodes}
          fallback={`node:${parent}`} onadd={addLan} onaddress={updateAddress} />
      {/key}
    {/if}
  {:else}
    {#if !hasTailnet}<p class="hint">{t('discover.new_site_tailscale')}</p>{/if}
    <TailscaleList {known} onadd={addTailscale} />
  {/if}
</div>

<style>
  .badge { font-size: 11px; border-radius: 9px; padding: 0 6px; background: var(--accent); color: var(--bg, #fff); }
  .warn { border: 1px solid var(--amber); color: var(--amber); border-radius: 8px; padding: 8px 12px; font-size: 13px; }
</style>
