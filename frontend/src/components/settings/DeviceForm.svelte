<script>
  import { t } from '../../lib/i18n.svelte.js';
  import Help from '../Help.svelte';
  import { DEVICE_TYPES } from '../../lib/wizard.js';
  import { MAX_LAN_PORTS, MAX_WAN_PORTS, PORT_TYPES, cleanPorts, socketChoices, uplinkChoices } from '../../lib/sockets.js';
  import { api } from '../../lib/api.js';
  import { cleanMonitor, defaultParent, descendants, isAlwaysOn, isDynamicIp, mayLeave, monitorProblem, newMonitor, NO_CHECK_TYPES, siteOf } from '../../lib/editing.js';
  import { LINK_LOOKS, canMesh, fittingKind, lookFields, pickedLook } from '../../lib/links.js';
  import { cleanMacInput } from '../../lib/mac.js';
  import MonitorFields from './MonitorFields.svelte';
  import TestButton from '../TestButton.svelte';
  import { untrack } from 'svelte';

  /** node: form copy (with fieldRows); nodes: all draft nodes; sites: draft sites */
  let { node = $bindable(), nodes, sites, onapply, oncancel, ondelete } = $props();

  // a check that cannot work yet (HA without entity, HTTP without URL) blocks "Done"
  const problem = $derived(cleanMacInput(node.mac) === null ? 'settings.mac_invalid' : monitorProblem(node.monitor));
  let tried = $state(false);
  function done() {
    tried = true;
    if (problem === 'settings.mac_invalid') open.advanced = true; // show the field the message is about
    const ok = !problem; // read before applying: the form (and `node`) is gone afterwards
    if (ok) onapply();
    return ok;
  }
  /** Settings' Save takes an open form along: apply it, false when something is missing. */
  export const tryApply = () => done();

  // Three layers: what every device needs is always shown; ports and cables, behaviour
  // and the advanced values are folded, each with a one-line summary, and open on
  // their own when they hold something that was set.
  const HUBS = ['router', 'switch', 'ap', 'modem5g', 'hub'];
  const filled = (v) => v !== '' && v !== null && v !== undefined && v !== 0;
  const open = $state(untrack(() => ({
    ports: [node.link?.socket, node.link?.uplink_socket, node.link?.port, node.link?.label, node.ports?.lan, node.ports?.sfp, node.ports?.wan].some(filled),
    behavior: !!node.dhcp || [node.always_on, node.dynamic_ip, node.may_leave].some((v) => typeof v === 'boolean') || (!!node.hub && !HUBS.includes(node.type)),
    advanced: !!(node.mac || node.tailscale || node.pangolin || node.snmp || node.iperf3 || node.fieldRows?.length),
  })));
  const sumPorts = $derived([
    filled(node.ports?.lan) ? `${node.ports.lan} LAN` : '', filled(node.ports?.sfp) ? `${node.ports.sfp} SFP` : '',
    filled(node.ports?.wan) ? `${node.ports.wan} WAN` : '',
    filled(node.link?.socket) ? t('settings.link_socket_n', { n: node.link.socket }) : '', node.link?.port || '', node.link?.label || '',
  ].filter(Boolean).join(' · '));
  const sumBehavior = $derived([
    node.hub ? 'hub' : '', ...(NO_CHECK_TYPES.has(node.type) ? [] : [node.dhcp ? 'dhcp' : '', isAlwaysOn(node) ? 'always_on' : '',
      isDynamicIp(node) ? 'dynamic_ip' : '', mayLeave(node) ? 'may_leave' : '']),
  ].filter(Boolean).map((k) => t(`settings.sum.${k}`)).join(' · '));
  const sumAdvanced = $derived([node.mac ? 'MAC' : '', node.tailscale ? 'Tailscale' : '', node.pangolin ? 'Pangolin' : '', node.snmp ? 'SNMP' : '', node.iperf3 ? 'iperf3' : '',
    node.fieldRows?.length ? t('settings.fields') : ''].filter(Boolean).join(' · '));
  // ping, Tailscale and UniFi checks talk to an address: without one the device is only drawn
  const noTarget = $derived(!!node.monitor && ['ping', 'tailscale', 'unifi'].includes(node.monitor.type)
    && !String(node.address || '').trim() && !String(node.monitor.target || '').trim());

  // Enter in a field = Done, Escape = Cancel
  function keys(e) {
    if (e.isComposing || e.defaultPrevented) return;
    if (e.key === 'Escape') { e.preventDefault(); oncancel?.(); }
    else if (e.key === 'Enter' && e.target.tagName === 'INPUT' && e.target.type !== 'checkbox') { e.preventDefault(); done(); }
  }

  const ALL_TYPES = ['internet', 'modem5g', ...DEVICE_TYPES.filter((x) => x !== 'other'), 'tailscale', 'pangolin', 'other'];
  // a VM or container on a NAS, server… "runs on" it; anywhere else it is a cable again
  function fitLink(type, parent) {
    const kind = fittingKind(node.link?.kind, type, nodes.find((n) => n.id === parent)?.type);
    if (node.link && kind !== node.link.kind) Object.assign(node.link, lookFields(kind));
  }
  // the Pangolin server has a check of its own; the ping a new device starts with needs an address
  function typeChanged() {
    if (node.type === 'pangolin' && (!node.monitor || (node.monitor.type === 'ping' && noTarget))) node.monitor = newMonitor('pangolin');
    else if (node.type !== 'pangolin' && node.monitor?.type === 'pangolin') node.monitor = newMonitor('ping');
  }
  // the sites of the connected Pangolin, offered while typing (loaded once)
  let pgSites = $state(null);
  function loadSites() {
    if (pgSites !== null) return;
    pgSites = [];
    api.pangolinSites().then((res) => { pgSites = res.sites || []; }).catch(() => {});
  }
  const pgSite = $derived(pgSites?.find((s) => s.id === String(node.pangolin || '').trim()));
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
  // "Port on this device": the socket of its own the cable to the parent is in (link.uplink_socket)
  const ownSockets = $derived(uplinkChoices({ ...node, ports: cleanPorts(node.type, node.ports?.lan, node.ports?.wan, node.ports?.sfp) }, nodes));
  const portText = (c) => (c.by ? t('settings.link_socket_now', { n: c.n, name: nameIn(c.by) }) : t('settings.link_socket_n', { n: c.n }))
    + (c.sfp ? ' · SFP' : '');
  const nameIn = (id) => nodes.find((n) => n.id === id)?.name || id;
  // a pin that no longer fits (other parent, Wi-Fi, port taken) goes back to automatic
  $effect(() => {
    const cur = Number(node.link?.socket);
    if (node.link && node.link.socket !== '' && node.link.socket != null && !sockets.some((c) => c.n === cur)) node.link.socket = '';
  });
  const testNode = $derived({ name: node.name || node.id, address: node.address, tailscale: node.tailscale || undefined, monitor: cleanMonitor($state.snapshot(node.monitor)) });
</script>

<!-- svelte-ignore a11y_no_static_element_interactions -->
<div class="box form" onkeydown={keys}>
  <div class="grid2">
    <label class="field"><span>{t('common.name')}</span><input class="input" bind:value={node.name} /></label>
    <label class="field"><span>{t('wizard.site.type')}{#if node.type === 'switch' || node.type === 'ap'}<Help term={node.type} />{/if}</span>
      <select class="input" bind:value={node.type} onchange={(e) => { fitLink(e.currentTarget.value, node.parent); typeChanged(); }}>
        {#each ALL_TYPES as ty (ty)}<option value={ty}>{t(`node_type.${ty}`)}</option>{/each}
      </select></label>
  </div>

  <div class="grid2">
    <label class="field"><span>{t('settings.site')}</span>
      <select class="input" value={node.loc} onchange={changeSite}>
        {#each sites as s (s.id)}<option value={s.id}>{s.name}</option>{/each}
      </select></label>
    <label class="field"><span>{t('settings.connected_to')}</span>
      <select class="input" bind:value={node.parent} onchange={(e) => fitLink(node.type, e.currentTarget.value)}>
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
    <label class="field"><span>{t('wizard.site.link')}</span>
      <select class="input" value={pickedLook(node.link)}
        onchange={(e) => Object.assign(node.link, lookFields(e.currentTarget.value))}>
        {#each LINK_LOOKS as k (k)}<option value={k}>{t(`link.${k}`)}</option>{/each}
      </select></label>
    {#if canMesh(node.type, node.link)}
      <div class="opt mesh">
        <label class="check"><input type="checkbox" bind:checked={node.link.mesh} />{t('settings.mesh')}</label>
        <p class="hint">{t('settings.mesh_hint')}</p>
      </div>
    {/if}
    {#if siteOf(nodes, node.parent) !== node.loc}<p class="hint">{t('settings.cross_site_hint')}</p>{/if}
  {/if}

  <div class="grid2">
    <label class="field"><span>{t('wizard.site.address_optional')}</span>
      <input class="input" bind:value={node.address} placeholder="192.168.1.10" /></label>
    <label class="field"><span>{t('settings.meta')}</span>
      <input class="input" bind:value={node.meta} placeholder={t('settings.meta_ph')} /></label>
  </div>

  <MonitorFields bind:monitor={node.monitor} address={node.address} showErrors={tried} />
  {#if noTarget}<p class="warn" role="status">{t('settings.check_needs_address')}</p>{/if}
  {#if node.monitor}<TestButton node={testNode} />{/if}

  {#if node.parent || PORT_TYPES.includes(node.type)}
  <details class="sec" bind:open={open.ports}>
    <summary><b>{t('settings.section_ports')}</b><small>{sumPorts || t('settings.section_default')}</small></summary>
    {#if node.parent}
    <label class="field"><span>{t('settings.link_label')}</span>
      <input class="input" bind:value={node.link.label} placeholder="1 Gbit" />
      <small>{t('settings.link_label_hint')}</small></label>
    {#if sockets.length}
      <label class="field"><span>{t('settings.link_socket', { name: parentNode?.name || '' })}</span>
        <select class="input" bind:value={node.link.socket}>
          <option value="">{t('settings.link_socket_auto')}</option>
          {#each sockets as c (c.n)}
            <option value={c.n}>{portText(c)}</option>
          {/each}
        </select>
        <small>{t('settings.link_socket_hint')}</small></label>
    {/if}
    {#if ownSockets.length}
      <label class="field"><span>{t('settings.uplink_socket')}</span>
        <select class="input" value={String(node.link.uplink_socket ?? '')} onchange={(e) => { node.link.uplink_socket = e.currentTarget.value; }}>
          <option value="">{t('settings.uplink_socket_auto')}</option>
          {#each ownSockets as c (c.n)}<option value={String(c.n)}>{portText(c)}</option>{/each}
        </select>
        <small>{t('settings.uplink_socket_hint')}</small></label>
    {/if}
    {#if snmpSide}
      <label class="field"><span>{t('settings.link_port')}</span>
        <input class="input" bind:value={node.link.port} placeholder="Gi1/0/5" />
        <small>{t(snmpSide === 'parent' ? 'settings.link_port_hint' : 'settings.link_port_hint_self',
          { name: nodes.find((n) => n.id === node.parent)?.name || '' })}</small></label>
    {/if}
    {/if}
  {#if PORT_TYPES.includes(node.type)}
    <div class="grid2">
      <label class="field"><span>{t('settings.ports_lan')}</span>
        <input class="input" type="number" min="0" max={MAX_LAN_PORTS} step="1" inputmode="numeric"
          bind:value={node.ports.lan} placeholder={{ switch: '8', nas: '1' }[node.type] || '4'} /></label>
      <label class="field"><span>{t('settings.ports_sfp')}</span>
        <input class="input" type="number" min="0" max={MAX_LAN_PORTS} step="1" inputmode="numeric"
          bind:value={node.ports.sfp} placeholder="0" /></label>
      {#if node.type === 'router'}
        <label class="field"><span>{t('settings.ports_wan')}</span>
          <input class="input" type="number" min="0" max={MAX_WAN_PORTS} step="1" inputmode="numeric"
            bind:value={node.ports.wan} placeholder="1" /></label>
      {/if}
    </div>
    <p class="hint ports-hint">{t('settings.ports_hint')}</p>
  {/if}
  </details>
  {/if}

  <details class="sec" bind:open={open.behavior}>
    <summary><b>{t('settings.section_behavior')}</b><small>{sumBehavior || t('settings.section_default')}</small></summary>
  <label class="check"><input type="checkbox" bind:checked={node.hub} />{t('settings.hub')}</label>
  {#if !NO_CHECK_TYPES.has(node.type)}
    <div class="opt">
      <label class="check"><input type="checkbox" bind:checked={node.dhcp} />{t('settings.dhcp')}</label>
      <p class="hint">{t('settings.dhcp_hint')}</p>
    </div>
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
  </details>

  <details class="sec" bind:open={open.advanced}>
    <summary><b>{t('settings.section_advanced')}</b><small>{sumAdvanced || t('settings.section_default')}</small></summary>
  <label class="field"><span>{t('settings.mac')}</span>
    <input class="input mono" bind:value={node.mac} placeholder="AA:BB:CC:DD:EE:FF" autocomplete="off" spellcheck="false"
      aria-invalid={tried && cleanMacInput(node.mac) === null} />
    <small>{t('settings.mac_hint')}</small></label>
  <label class="field"><span>{t('settings.tailscale')}<Help term="tailscale" /></span>
    <input class="input" bind:value={node.tailscale} placeholder="100.x.y.z" />
    <small>{t('settings.tailscale_hint')}</small></label>
  {#if node.type !== 'pangolin'}
    <label class="field"><span>{t('settings.pangolin')}</span>
      <input class="input" bind:value={node.pangolin} onfocus={loadSites} list="pangolin-sites" autocomplete="off" />
      <datalist id="pangolin-sites">{#each pgSites || [] as s (s.id)}<option value={s.id}>{s.name}</option>{/each}</datalist>
      <small>{pgSite ? pgSite.name : t('settings.pangolin_hint')}</small></label>
  {/if}
  <div class="opt">
    <div class="withhelp"><label class="check"><input type="checkbox" bind:checked={node.snmp} disabled={!node.address} />{t('settings.snmp')}</label><Help term="snmp" /></div>
    <p class="hint">{t('settings.snmp_hint')}</p>
  </div>
  <div class="opt">
    <label class="check"><input type="checkbox" bind:checked={node.iperf3} disabled={!node.address} />{t('settings.iperf3')}</label>
    <p class="hint">{t('settings.iperf3_hint')}</p>
  </div>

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
  </details>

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
  .opt.mesh { margin: 0 0 14px; }
  h4 { font-size: 13px; margin: 18px 0 4px; }
  .frow { display: grid; grid-template-columns: 1fr 2fr auto; gap: 8px; margin-bottom: 8px; }
  .err { color: var(--red); font-size: 12.5px; margin: 8px 0 0; text-align: right; }
  .warn { border: 1px solid var(--amber); color: var(--amber); border-radius: 8px; padding: 7px 12px; font-size: 12.5px; margin: 0 0 10px; }
  .sec { border-top: 1px solid var(--line); padding: 2px 0; }
  .sec[open] { padding-bottom: 12px; }
  .sec summary { cursor: pointer; display: flex; align-items: baseline; gap: 10px; padding: 9px 0; font-size: 13px; list-style: none; }
  .sec summary::-webkit-details-marker { display: none; }
  .sec summary::before { content: '›'; color: var(--muted); display: inline-block; width: 10px; transition: transform .15s; }
  .sec[open] summary::before { transform: rotate(90deg); }
  .sec summary small { color: var(--muted); font-size: 12px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; min-width: 0; }
  .sec summary:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; border-radius: 4px; }
  .actions { border-top: 1px solid var(--line); padding-top: 12px; }
</style>
