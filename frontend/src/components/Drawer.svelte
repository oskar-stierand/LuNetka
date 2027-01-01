<script>
  import { t } from '../lib/i18n.svelte.js';
  import { statusText } from '../lib/status.js';
  import NodeHistory from './NodeHistory.svelte';
  import OutagesInfo from './OutagesInfo.svelte';
  import LinkInfo from './LinkInfo.svelte';
  import PortScan from './PortScan.svelte';
  import PangolinInfo from './PangolinInfo.svelte';
  import UnifiInfo from './UnifiInfo.svelte';
  import AbsenceActions from './AbsenceActions.svelte';
  import { askedAbout, stateOf } from '../lib/absence.js';
  import AddressNotice from './AddressNotice.svelte';
  import { addressNow } from '../lib/address.js';
  import { macRow } from '../lib/mac.js';
  import { checkName, MAX_NAME } from '../lib/rename.js';

  // parent: the node this one is plugged into; mine: this browser is this device
  // (the speed test is offered here); nameOf/ondone: see SpeedTest.svelte
  // ports: the device's port plan (lib/sockets.js), null without a port count
  // socket: the LAN port of the parent this device's cable is in (null = none / unknown)
  // onback/backLabel: opened from the change log, which shares the right side: "← back" to it
  let { onback = null, backLabel = '', node = null, status = null, parent = null, ports = null, socket = null, mesh = null, mine = false, nameOf = (id) => id, ondone = null,
    onclose, onedit, onfind = null, onmonitor = null, canEdit = false, onask = null, onrename = null,
    outages = false, onexplainoutages = null, onaddress = null, onabsence = null } = $props();
  // mesh: 'node' | 'main' in a mesh network (links.js meshRoles), else null
  // onabsence(id, body): keep or remove a device long out of the network, null when not logged in
  // onfind(id): search the network of a DHCP server, null when not logged in
  // onaddress(id, body): the answer to a new IP address, null when not logged in

  // On the document, not the window: this runs before the map's wiring mode hears the key
  // (TopologyMap.svelte, on the window) and marks it as used, so one Escape closes the drawer
  // and the next one the wiring mode, not both at once.
  function onkeydown(e) {
    if (e.key !== 'Escape' || !node || renaming || e.defaultPrevented) return;
    e.preventDefault();
    onclose?.();
  }

  const addr = $derived(addressNow(node, status));
  const mac = $derived(node ? macRow(node, status) : null);

  // ---- rename in place (admin only: onrename(id, name) saves the config and resolves when done)
  let renaming = $state(false);
  let nameInput = $state('');
  let renameState = $state(null); // null | saving | saved | error
  let renameError = $state('');
  let field = $state();
  let shownFor = null;
  $effect(() => { // another device: leave the editor
    if (node?.id !== shownFor) {
      shownFor = node?.id;
      renaming = false;
      renameState = null;
      renameError = '';
    }
  });

  function startRename() {
    if (!onrename || renameState === 'saving') return;
    nameInput = node.name;
    renameError = '';
    renameState = null;
    renaming = true;
    setTimeout(() => { field?.focus(); field?.select(); });
  }

  async function commitRename() {
    if (!renaming) return;
    const check = checkName(nameInput, node.name);
    if (!check.ok) {
      renameError = t(check.error, { max: MAX_NAME });
      field?.focus();
      return;
    }
    renaming = false;
    renameError = '';
    if (check.same) return;
    renameState = 'saving';
    try {
      await onrename(node.id, check.name);
      renameState = 'saved';
      setTimeout(() => { if (renameState === 'saved') renameState = null; }, 2000);
    } catch (e) {
      renameState = 'error';
      renameError = t(e?.key || 'rename.failed'); // App throws {key}: an i18n key
    }
  }

  function cancelRename() {
    renaming = false;
    renameError = '';
  }

  function renameKey(e) {
    if (e.key === 'Enter') { e.preventDefault(); commitRename(); }
    else if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); cancelRename(); }
  }
</script>

<svelte:document {onkeydown} />

<aside class="drawer" class:open={!!node} aria-hidden={!node}>
  {#if node}
    <button class="close" type="button" onclick={onclose} aria-label={t('drawer.close')}>×</button>
    {#if onback}<button class="back" type="button" onclick={onback}>← {backLabel}</button>{/if}
    {#if renaming}
      <div class="rename">
        <label class="sr-only" for="rename-{node.id}">{t('rename.label')}</label>
        <input id="rename-{node.id}" class="name-input" bind:this={field} bind:value={nameInput} maxlength={MAX_NAME + 20}
          onkeydown={renameKey} onblur={commitRename} autocomplete="off" spellcheck="false"
          aria-invalid={!!renameError} aria-describedby="rename-hint-{node.id}" />
        <div class="rename-hint" id="rename-hint-{node.id}">{renameError || t('rename.hint')}</div>
      </div>
    {:else if onrename}
      <h2 class="editable">
        <button class="name-btn" type="button" onclick={startRename} title={t('rename.title')}>
          <span>{node.name}</span><span class="pencil" aria-hidden="true">✎</span>
          <span class="sr-only">{t('rename.title')}</span>
        </button>
        {#if renameState}
          <span class="rename-state {renameState}" role="status">
            {renameState === 'saving' ? t('rename.saving') : renameState === 'saved' ? `✓ ${t('rename.saved')}` : ''}</span>
        {/if}
      </h2>
      {#if renameState === 'error'}<div class="rename-error" role="alert">{renameError}</div>{/if}
    {:else}
      <h2>{node.name}</h2>
    {/if}

    {#if node.meta}<div class="dsub">{node.meta}</div>{/if}
    {#key node.id}<AddressNotice {node} {status} onanswer={onaddress} />
      {#if onabsence && askedAbout(status)}
        <section class="ask" role="status">
          <b>{t('absence.title')}</b>
          <p>{t('absence.text')}</p>
          <AbsenceActions nodeId={node.id} onanswer={onabsence} />
        </section>
      {/if}{/key}
    <div class="row">
      <span class="k">{t('drawer.status')}</span>
      <span class="badge"><span class="dot {stateOf(status) || 'pending'}"></span>{statusText(status)}</span>
    </div>
    <div class="row">
      <span class="k">{t('drawer.monitor')}</span>
      <span class="v">{t(`monitor.${node.monitor?.type || 'none'}`)}</span>
    </div>
    {#if node.monitor?.type === 'unifi'}<UnifiInfo nodeId={node.id} {status} />{/if}
    {#if status?.tailscale && node.monitor?.type !== 'tailscale'}
      <div class="row">
        <span class="k">Tailscale</span>
        <span class="badge"><span class="dot {status.tailscale.state}"></span>{statusText(status.tailscale)}</span>
      </div>
    {/if}
    {#if status?.tailscale?.ip || node.tailscale}
      <div class="row"><span class="k">{t('drawer.tailscale_ip')}</span><span class="v mono">{status?.tailscale?.ip || node.tailscale}</span></div>
    {/if}
    {#if status?.pangolin}<PangolinInfo layer={status.pangolin} server={node.type === 'pangolin'} />{/if}
    {#if node.address}
      <div class="row"><span class="k">{t('drawer.address')}</span><span class="v"><span class="mono">{addr.address}</span>
          {#if addr.configured}<span class="vendor">{t('address.now', { address: addr.configured })}</span>{/if}</span></div>
    {/if}
    {#if mac}
      <div class="row"><span class="k">{t('drawer.mac')}</span>
        <span class="v"><span class="mono">{mac.mac}</span>
          {#if mac.vendor || mac.private}<span class="vendor">{mac.vendor || t('drawer.mac_private')}</span>{/if}</span></div>
    {/if}
    {#if mesh}
      <div class="row"><span class="k">{t('drawer.role')}</span><span class="v">{t(`drawer.mesh_${mesh}`)}</span></div>
    {/if}
    {#if node.dhcp}
      <div class="row"><span class="k">{t('drawer.role')}</span><span class="v">{t('drawer.dhcp')}</span></div>
      {#if onfind}
        <button class="btn secondary small find" type="button" onclick={() => onfind(node.id)}>{t('drawer.dhcp_find')}</button>
      {/if}
    {/if}
    {#if socket && parent}
      <div class="row"><span class="k">{t('drawer.socket')}</span>
        <span class="v">{t('drawer.socket_on', { n: socket, name: parent.name })}</span></div>
    {/if}
    {#if ports}
      <div class="row"><span class="k">{t('drawer.ports_lan')}</span>
        <span class="v">{t('drawer.ports_usage', { used: ports.used, free: ports.free, total: ports.total })}</span></div>
      {#if ports.used}
        <ul class="socks">
          {#each ports.lan.filter((x) => x.id) as x (x.n)}
            <li><span class="sn">{x.n}</span>{nameOf(x.id)}{x.sfp ? ' · SFP' : ''}{x.up ? ` · ${t('drawer.socket_uplink')}` : ''}</li>
          {/each}
        </ul>
      {/if}
      {#each ports.wan as w (w.n)}
        <div class="row"><span class="k">{t('drawer.ports_wan')}{ports.wan.length > 1 ? ` ${w.n}` : ''}</span>
          <span class="v">{w.id ? nameOf(w.id) : t('drawer.port_free')}</span></div>
      {/each}
      {#if ports.over.length}
        <div class="row over"><span class="k">{t('drawer.ports_over')}</span>
          <span class="v">{ports.over.map(nameOf).join(', ')}</span></div>
      {/if}
    {/if}
    {#each Object.entries(node.fields || {}) as [k, v] (k)}
      <div class="row"><span class="k">{k}</span><span class="v mono">{v}</span></div>
    {/each}
    {#if node.parent}
      <LinkInfo {node} {parent} link={status?.link} {mine} {canEdit} {nameOf} {ondone} />
    {/if}
    {#if node.monitor}<NodeHistory nodeId={node.id} />{/if}
    {#if node.monitor && outages}<OutagesInfo nodeId={node.id} {nameOf} onexplain={onexplainoutages} />{/if}
    {#if canEdit && (node.address || node.tailscale)}<PortScan {node} {onmonitor} />{/if}
    {#if onask}
      <button class="btn secondary small edit" type="button" onclick={() => onask(node.id)}>✦ {t('assistant.ask')}</button>
    {/if}
    {#if onedit}
      <button class="btn secondary small edit" type="button" onclick={() => onedit(node.id)}>
        ✎ {canEdit ? t('drawer.edit') : t('drawer.edit_login')}</button>
    {/if}
  {/if}
</aside>

<style>
  .ask { margin: 12px 0; padding: 10px 12px; border: 1px solid var(--line); border-left: 3px solid var(--grey);
    border-radius: 8px; background: var(--bg); font-size: 13px; }
  .ask p { margin: 4px 0; line-height: 1.5; color: var(--muted); }
  .drawer {
    position: fixed; top: 0; right: 0; height: 100%; width: min(330px, 100%); background: var(--panel2);
    border-left: 1px solid var(--line); transform: translateX(100%); transition: 0.22s; z-index: 50;
    padding: 20px; overflow: auto; box-shadow: -8px 0 30px rgba(0, 0, 0, 0.4); visibility: hidden;
  }
  .drawer.open { transform: translateX(0); visibility: visible; }
  .close { position: absolute; top: 10px; right: 12px; cursor: pointer; color: var(--muted); font-size: 22px; border: 0; background: none; }
  .close:hover { color: var(--text); }
  .back { display: block; border: 0; background: none; color: var(--accent); cursor: pointer; font: inherit; font-size: 12px; padding: 0; margin: -6px 0 10px; }
  .back:hover { text-decoration: underline; }
  h2 { font-size: 16px; margin: 0 36px 2px 0; }
  /* the name, editable in place (admin): a quiet pencil on hover, always shown on touch */
  .name-btn {
    display: inline-flex; align-items: center; gap: 6px; max-width: 100%; padding: 2px 6px; margin: -2px -6px;
    border: 1px solid transparent; border-radius: 6px; background: none; color: inherit; font: inherit;
    text-align: left; cursor: text; overflow-wrap: anywhere;
  }
  .name-btn:hover { border-color: var(--line); }
  .name-btn:focus-visible { outline: 2px solid var(--accent); outline-offset: 1px; }
  .pencil { color: var(--muted); font-size: 13px; font-weight: 400; opacity: 0; transition: opacity 0.15s; }
  .name-btn:hover .pencil, .name-btn:focus-visible .pencil { opacity: 1; }
  @media (hover: none) { .pencil { opacity: 1; } }
  .rename { margin: -3px 36px 2px -6px; }
  .name-input {
    width: 100%; font: inherit; font-size: 16px; font-weight: 600; color: var(--text); background: var(--bg);
    border: 1px solid var(--accent); border-radius: 6px; padding: 2px 6px;
  }
  .name-input:focus { outline: 2px solid var(--accent); outline-offset: 0; }
  .name-input[aria-invalid='true'] { border-color: var(--red); outline-color: var(--red); }
  .rename-hint { color: var(--muted); font-size: 11px; margin: 4px 0 0 6px; }
  .name-input[aria-invalid='true'] + .rename-hint { color: var(--red); }
  .rename-state { font-size: 11.5px; font-weight: 400; color: var(--muted); margin-left: 6px; white-space: nowrap; }
  .rename-state.saved { color: var(--green); }
  .rename-error { color: var(--red); font-size: 11.5px; margin: 2px 0 4px; }
  .vendor { display: block; color: var(--muted); font-size: 11.5px; margin-top: 2px; }
  .sr-only { position: absolute; width: 1px; height: 1px; padding: 0; margin: -1px; overflow: hidden; clip: rect(0 0 0 0); white-space: nowrap; border: 0; }
  .dsub { color: var(--muted); font-size: 12px; margin-bottom: 16px; }
  .row { display: flex; justify-content: space-between; gap: 12px; padding: 8px 0; border-bottom: 1px solid var(--line); font-size: 12.5px; }
  .k { color: var(--muted); }
  /* which device is in which LAN port (a device with a port count) */
  .socks { list-style: none; margin: 0; padding: 6px 0 8px; border-bottom: 1px solid var(--line); font-size: 12px;
    display: grid; grid-template-columns: repeat(auto-fill, minmax(140px, 1fr)); gap: 3px 10px; }
  .socks li { display: flex; gap: 6px; align-items: baseline; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .sn { color: var(--muted); font-variant-numeric: tabular-nums; min-width: 18px; text-align: right; }
  .v { text-align: right; }
  .mono { font-family: ui-monospace, Menlo, monospace; font-size: 11.5px; }
  .find { margin: 10px 0 4px; width: 100%; }
  .edit { margin-top: 18px; width: 100%; }
  .row.over .k, .row.over .v { color: var(--red); }
  .badge { display: inline-flex; align-items: center; gap: 6px; font-size: 12px; text-align: right; }
</style>
