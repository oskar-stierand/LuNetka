<script>
  import { t } from '../lib/i18n.svelte.js';
  import { statusText } from '../lib/status.js';
  import NodeHistory from './NodeHistory.svelte';
  import LinkInfo from './LinkInfo.svelte';
  import PortScan from './PortScan.svelte';
  import UnifiInfo from './UnifiInfo.svelte';

  // parent: the node this one is plugged into; mine: this browser is this device
  // (the speed test is offered here); nameOf/ondone: see SpeedTest.svelte
  // ports: the device's port plan (lib/sockets.js), null without a port count
  // socket: the LAN port of the parent this device's cable is in (null = none / unknown)
  let { node = null, status = null, parent = null, ports = null, socket = null, mine = false, nameOf = (id) => id, ondone = null,
    onclose, onedit, onmonitor = null, canEdit = false, onask = null } = $props();

  function onkeydown(e) {
    if (e.key === 'Escape' && node) onclose?.();
  }
</script>

<svelte:window {onkeydown} />

<aside class="drawer" class:open={!!node} aria-hidden={!node}>
  {#if node}
    <button class="close" type="button" onclick={onclose} aria-label={t('drawer.close')}>×</button>
    <h2>{node.name}</h2>
    {#if node.meta}<div class="dsub">{node.meta}</div>{/if}
    <div class="row">
      <span class="k">{t('drawer.status')}</span>
      <span class="badge"><span class="dot {status?.state || 'pending'}"></span>{statusText(status)}</span>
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
    {#if node.address}
      <div class="row"><span class="k">{t('drawer.address')}</span><span class="v mono">{node.address}</span></div>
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
            <li><span class="sn">{x.n}</span>{nameOf(x.id)}{x.up ? ` · ${t('drawer.socket_uplink')}` : ''}</li>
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
  .drawer {
    position: fixed; top: 0; right: 0; height: 100%; width: min(330px, 100%); background: var(--panel2);
    border-left: 1px solid var(--line); transform: translateX(100%); transition: 0.22s; z-index: 50;
    padding: 20px; overflow: auto; box-shadow: -8px 0 30px rgba(0, 0, 0, 0.4); visibility: hidden;
  }
  .drawer.open { transform: translateX(0); visibility: visible; }
  .close { position: absolute; top: 10px; right: 12px; cursor: pointer; color: var(--muted); font-size: 22px; border: 0; background: none; }
  .close:hover { color: var(--text); }
  h2 { font-size: 16px; margin: 0 36px 2px 0; }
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
  .edit { margin-top: 18px; width: 100%; }
  .row.over .k, .row.over .v { color: var(--red); }
  .badge { display: inline-flex; align-items: center; gap: 6px; font-size: 12px; text-align: right; }
</style>
