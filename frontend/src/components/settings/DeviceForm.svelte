<script>
  import { t } from '../../lib/i18n.svelte.js';
  import { DEVICE_TYPES } from '../../lib/wizard.js';
  import { MAX_LAN_PORTS, MAX_WAN_PORTS, PORT_TYPES, socketChoices } from '../../lib/sockets.js';
  import { cleanMonitor, defaultParent, descendants, isAlwaysOn, isDynamicIp, mayLeave, monitorProblem, NO_CHECK_TYPES, siteOf } from '../../lib/editing.js';
  import { cleanMacInput } from '../../lib/mac.js';
  import MonitorFields from './MonitorFields.svelte';
  import TestButton from '../TestButton.svelte';

  /** node: form copy (with fieldRows); nodes: all draft nodes; sites: draft sites */
  let { node = $bindable(), nodes, sites, onapply, oncancel, ondelete } = $props();

  // a check that cannot work yet (HA without entity, HTTP without URL) blocks "Done"
  const problem = $derived(cleanMacInput(node.mac) === null ? 'settings.mac_invalid' : monitorProblem(node.monitor));
  let tried = $state(false);
  function done() {
    tried = true;
    if (!problem) onapply();
  }

  const ALL_TYPES = ['internet', 'modem5g', ...DEVICE_TYPES.filter((x) => x !== 'other'), 'tailscale', 'other'];
  const blocked = $derived(descendants(nodes, node.id));
  const parents = $derived(nodes.filter((n) => !blocked.has(n.id)));
  // "Connected to" lists the devices of the chosen location first, the rest below
  const here = $derived(parents.filter((p) => siteOf(nodes, p.id) === node.loc));
  const elsewhere = $derived(parents.filter((p) => siteOf(nodes, p.id) !== node.loc));

  function changeSite(e) {
    node.loc = e.currentTarget.value;
    // a parent from the old location would pull the device back there
    if (node.parent && siteOf(nodes, node.parent) !== node.loc) node.parent = defaultParent(parents, node.loc);
  }
  const siteName = (id) => sites.find((s) => s.id === siteOf(nodes, id))?.name || '';
  const hasChildren = $derived(nodes.some((n) => n.parent === node.id));
  // where the switch port of this link is read over SNMP: on the parent, or on this device
  const snmpSide = $derived(nodes.find((n) => n.id === node.parent)?.snmp ? 'parent' : node.snmp ? 'self' : null);
  // "Port on <parent>": a cable into a parent with a port count can be pinned to one of
  // its LAN ports (link.socket); empty = the next free port, as before
  const parentNode = $derived(nodes.find((n) => n.id === node.parent) || null);
  const sockets = $derived((node.link?.kind || 'cable') === 'cable' ? socketChoices(parentNode, nodes, node.id) : []);
  const nameIn = (id) => nodes.find((n) => n.id === id)?.name || id;
  // a pin that no longer fits (other parent, Wi-Fi, port taken) goes back to automatic
  $effect(() => {
    const cur = Number(node.link?.socket);
    if (node.link && node.link.socket !== '' && node.link.socket != null && !sockets.some((c) => c.n === cur)) node.link.socket = '';
  });
  const testNode = $derived({ name: node.name || node.id, address: node.address, tailscale: node.tailscale || undefined, monitor: cleanMonitor($state.snapshot(node.monitor)) });
</script>

<div class="box form">
  <div class="grid2">
    <label class="field"><span>{t('common.name')}</span><input class="input" bind:value={node.name} /></label>
    <label class="field"><span>{t('wizard.site.type')}</span>
      <select class="input" bind:value={node.type}>
        {#each ALL_TYPES as ty (ty)}<option value={ty}>{t(`node_type.${ty}`)}</option>{/each}
      </select></label>
  </div>

  <div class="grid2">
    <label class="field"><span>{t('settings.site')}</span>
      <select class="input" value={node.loc} onchange={changeSite}>
        {#each sites as s (s.id)}<option value={s.id}>{s.name}</option>{/each}
      </select></label>
    <label class="field"><span>{t('settings.connected_to')}</span>
      <select class="input" bind:value={node.parent}>
        <option value="">{t('settings.no_parent')}</option>
        {#each here as p (p.id)}<option value={p.id}>{p.name}</option>{/each}
        {#if elsewhere.length}
          <optgroup label={t('settings.other_sites')}>
            {#each elsewhere as p (p.id)}<option value={p.id}>{p.name} — {siteName(p.id)}</option>{/each}
          </optgroup>
        {/if}
      </select></label>
  </div>
  {#if node.parent}
    <div class="grid2">
      <label class="field"><span>{t('wizard.site.link')}</span>
        <select class="input" bind:value={node.link.kind}>
          {#each ['cable', 'wifi', 'internet', 'tailscale'] as k (k)}<option value={k}>{t(`link.${k}`)}</option>{/each}
        </select></label>
      <label class="field"><span>{t('settings.link_label')}</span>
        <input class="input" bind:value={node.link.label} placeholder="1 Gbit" />
        <small>{t('settings.link_label_hint')}</small></label>
    </div>
    {#if sockets.length}
      <label class="field"><span>{t('settings.link_socket', { name: parentNode?.name || '' })}</span>
        <select class="input" bind:value={node.link.socket}>
          <option value="">{t('settings.link_socket_auto')}</option>
          {#each sockets as c (c.n)}
            <option value={c.n}>{c.by ? t('settings.link_socket_now', { n: c.n, name: nameIn(c.by) }) : t('settings.link_socket_n', { n: c.n })}</option>
          {/each}
        </select>
        <small>{t('settings.link_socket_hint')}</small></label>
    {/if}
    {#if snmpSide}
      <label class="field"><span>{t('settings.link_port')}</span>
        <input class="input" bind:value={node.link.port} placeholder="Gi1/0/5" />
        <small>{t(snmpSide === 'parent' ? 'settings.link_port_hint' : 'settings.link_port_hint_self',
          { name: nodes.find((n) => n.id === node.parent)?.name || '' })}</small></label>
    {/if}
    {#if siteOf(nodes, node.parent) !== node.loc}<p class="hint">{t('settings.cross_site_hint')}</p>{/if}
  {/if}

  <div class="grid2">
    <label class="field"><span>{t('wizard.site.address_optional')}</span>
      <input class="input" bind:value={node.address} placeholder="192.168.1.10" /></label>
    <label class="field"><span>{t('settings.meta')}</span>
      <input class="input" bind:value={node.meta} placeholder={t('settings.meta_ph')} /></label>
  </div>
  {#if PORT_TYPES.includes(node.type)}
    <div class="grid2">
      <label class="field"><span>{t('settings.ports_lan')}</span>
        <input class="input" type="number" min="1" max={MAX_LAN_PORTS} step="1" inputmode="numeric"
          bind:value={node.ports.lan} placeholder={node.type === 'switch' ? '8' : '4'} /></label>
      {#if node.type === 'router'}
        <label class="field"><span>{t('settings.ports_wan')}</span>
          <input class="input" type="number" min="0" max={MAX_WAN_PORTS} step="1" inputmode="numeric"
            bind:value={node.ports.wan} placeholder="1" /></label>
      {/if}
    </div>
    <p class="hint ports-hint">{t('settings.ports_hint')}</p>
  {/if}
  <label class="field"><span>{t('settings.mac')}</span>
    <input class="input mono" bind:value={node.mac} placeholder="AA:BB:CC:DD:EE:FF" autocomplete="off" spellcheck="false"
      aria-invalid={tried && cleanMacInput(node.mac) === null} />
    <small>{t('settings.mac_hint')}</small></label>
  <label class="field"><span>{t('settings.tailscale')}</span>
    <input class="input" bind:value={node.tailscale} placeholder="100.x.y.z" />
    <small>{t('settings.tailscale_hint')}</small></label>
  <label class="check"><input type="checkbox" bind:checked={node.hub} />{t('settings.hub')}</label>
  {#if !NO_CHECK_TYPES.has(node.type)}
    <div class="opt">
      <label class="check"><input type="checkbox" checked={isAlwaysOn(node)}
        onchange={(e) => { node.always_on = e.currentTarget.checked; }} />{t('settings.always_on')}</label>
      <p class="hint">{t('settings.always_on_hint')}</p>
    </div>
    <div class="opt">
      <label class="check"><input type="checkbox" checked={isDynamicIp(node)}
        onchange={(e) => { node.dynamic_ip = e.currentTarget.checked; }} />{t('settings.dynamic_ip')}</label>
      <p class="hint">{t('settings.dynamic_ip_hint')}</p>
    </div>
    <div class="opt">
      <label class="check"><input type="checkbox" checked={mayLeave(node)}
        onchange={(e) => { node.may_leave = e.currentTarget.checked; }} />{t('settings.may_leave')}</label>
      <p class="hint">{t('settings.may_leave_hint')}</p>
    </div>
  {/if}
  <div class="opt">
    <label class="check"><input type="checkbox" bind:checked={node.snmp} disabled={!node.address} />{t('settings.snmp')}</label>
    <p class="hint">{t('settings.snmp_hint')}</p>
  </div>
  <div class="opt">
    <label class="check"><input type="checkbox" bind:checked={node.iperf3} disabled={!node.address} />{t('settings.iperf3')}</label>
    <p class="hint">{t('settings.iperf3_hint')}</p>
  </div>

  <MonitorFields bind:monitor={node.monitor} address={node.address} showErrors={tried} />
  {#if node.monitor}<TestButton node={testNode} />{/if}

  <h4>{t('settings.fields')}</h4>
  <p class="hint">{t('settings.fields_hint')}</p>
  {#each node.fieldRows as row, i (i)}
    <div class="frow">
      <input class="input" bind:value={row[0]} placeholder={t('settings.field_key')} aria-label={t('settings.field_key')} />
      <input class="input" bind:value={row[1]} placeholder={t('settings.field_value')} aria-label={t('settings.field_value')} />
      <button class="btn link" type="button" aria-label={t('common.remove')} title={t('common.remove')} onclick={() => node.fieldRows.splice(i, 1)}>×</button>
    </div>
  {/each}
  <button class="btn secondary small" type="button" onclick={() => node.fieldRows.push(['', ''])}>+ {t('settings.add_field')}</button>

  <div class="actions">
    {#if ondelete}
      <button class="btn danger" type="button" onclick={ondelete} disabled={hasChildren}
        title={hasChildren ? t('settings.delete_has_children') : ''}>{t('common.delete')}</button>
    {/if}
    <span class="spacer"></span>
    <button class="btn secondary" type="button" onclick={oncancel}>{t('common.cancel')}</button>
    <button class="btn" type="button" onclick={done}>{t('common.done')}</button>
  </div>
  {#if tried && problem}<p class="err" role="alert">{t(problem)}</p>{/if}
  {#if hasChildren && ondelete}<p class="hint">{t('settings.delete_has_children')}</p>{/if}
</div>

<style>
  .form { border-color: var(--accent); }
  .mono { font-family: ui-monospace, Menlo, monospace; }
  .opt { margin-top: 10px; }
  .ports-hint { margin: -4px 0 10px; }
  .opt .hint { margin: 2px 0 0 24px; }
  h4 { font-size: 13px; margin: 18px 0 4px; }
  .frow { display: grid; grid-template-columns: 1fr 2fr auto; gap: 8px; margin-bottom: 8px; }
  .err { color: var(--red); font-size: 12.5px; margin: 8px 0 0; text-align: right; }
</style>
