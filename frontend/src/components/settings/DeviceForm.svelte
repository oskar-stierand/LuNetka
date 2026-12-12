<script>
  import { t } from '../../lib/i18n.svelte.js';
  import { DEVICE_TYPES } from '../../lib/wizard.js';
  import { cleanMonitor, descendants, siteOf } from '../../lib/editing.js';
  import MonitorFields from './MonitorFields.svelte';
  import TestButton from '../TestButton.svelte';

  /** node: form copy (with fieldRows); nodes: all draft nodes; sites: draft sites */
  let { node = $bindable(), nodes, sites, onapply, oncancel, ondelete } = $props();

  const ALL_TYPES = ['internet', 'modem5g', ...DEVICE_TYPES.filter((x) => x !== 'other'), 'tailscale', 'other'];
  const blocked = $derived(descendants(nodes, node.id));
  const parents = $derived(nodes.filter((n) => !blocked.has(n.id)));
  const siteName = (id) => sites.find((s) => s.id === siteOf(nodes, id))?.name || '';
  const hasChildren = $derived(nodes.some((n) => n.parent === node.id));
  const testNode = $derived({ name: node.name || node.id, address: node.address, monitor: cleanMonitor($state.snapshot(node.monitor)) });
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
    <label class="field"><span>{t('settings.connected_to')}</span>
      <select class="input" bind:value={node.parent}>
        <option value="">{t('settings.no_parent')}</option>
        {#each parents as p (p.id)}<option value={p.id}>{p.name} — {siteName(p.id)}</option>{/each}
      </select></label>
    {#if node.parent}
      <div class="grid2 inner">
        <label class="field"><span>{t('wizard.site.link')}</span>
          <select class="input" bind:value={node.link.kind}>
            {#each ['cable', 'wifi', 'internet', 'tailscale'] as k (k)}<option value={k}>{t(`link.${k}`)}</option>{/each}
          </select></label>
        <label class="field"><span>{t('settings.link_label')}</span>
          <input class="input" bind:value={node.link.label} placeholder="1 Gbit" /></label>
      </div>
    {:else}
      <label class="field"><span>{t('settings.site')}</span>
        <select class="input" bind:value={node.site}>
          {#each sites as s (s.id)}<option value={s.id}>{s.name}</option>{/each}
        </select></label>
    {/if}
  </div>

  <div class="grid2">
    <label class="field"><span>{t('wizard.site.address_optional')}</span>
      <input class="input" bind:value={node.address} placeholder="192.168.1.10" /></label>
    <label class="field"><span>{t('settings.meta')}</span>
      <input class="input" bind:value={node.meta} placeholder={t('settings.meta_ph')} /></label>
  </div>
  <label class="check"><input type="checkbox" bind:checked={node.hub} />{t('settings.hub')}</label>

  <MonitorFields bind:monitor={node.monitor} address={node.address} />
  {#if node.monitor}<TestButton node={testNode} />{/if}

  <h4>{t('settings.fields')}</h4>
  <p class="hint">{t('settings.fields_hint')}</p>
  {#each node.fieldRows as row, i (i)}
    <div class="frow">
      <input class="input" bind:value={row[0]} placeholder={t('settings.field_key')} aria-label={t('settings.field_key')} />
      <input class="input" bind:value={row[1]} placeholder={t('settings.field_value')} aria-label={t('settings.field_value')} />
      <button class="btn link" type="button" onclick={() => node.fieldRows.splice(i, 1)}>×</button>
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
    <button class="btn" type="button" onclick={onapply}>{t('common.done')}</button>
  </div>
  {#if hasChildren && ondelete}<p class="hint">{t('settings.delete_has_children')}</p>{/if}
</div>

<style>
  .form { border-color: var(--accent); }
  .inner { gap: 0 10px; }
  h4 { font-size: 13px; margin: 18px 0 4px; }
  .frow { display: grid; grid-template-columns: 1fr 2fr auto; gap: 8px; margin-bottom: 8px; }
</style>
