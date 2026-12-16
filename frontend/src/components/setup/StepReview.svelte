<script>
  import { t } from '../../lib/i18n.svelte.js';
  import { NODE_ICONS } from '../../lib/icons.js';

  // compact: only the trees (the per-location preview in the wizard)
  let { config, compact = false } = $props();

  const children = $derived.by(() => {
    const m = {};
    for (const n of config.nodes) if (n.parent) (m[n.parent] ||= []).push(n);
    return m;
  });
  const roots = (siteId) => config.nodes.filter((n) => n.site === siteId && !n.parent);
</script>

{#snippet branch(n)}
  <li>
    <span class="ic">{@html NODE_ICONS[n.type] || NODE_ICONS.other}</span>
    <b>{n.name}</b>
    {#if n.address}<code>{n.address}</code>{/if}
    {#if n.monitor}<span class="tag">{t(`monitor.${n.monitor.type}`)}</span>{/if}
    {#if n.tailscale}<span class="tag ts" title={n.tailscale}>Tailscale {n.tailscale}</span>{/if}
    {#if children[n.id]}
      <ul>{#each children[n.id] as c (c.id)}{@render branch(c)}{/each}</ul>
    {/if}
  </li>
{/snippet}

{#if !compact}<p class="title">{config.title}</p>{/if}
{#each config.sites as s (s.id)}
  <div class="box">
    <h3>{s.name}</h3>
    <ul class="tree">{#each roots(s.id) as n (n.id)}{@render branch(n)}{/each}</ul>
  </div>
{/each}
{#if !compact}<p class="hint">{t('wizard.review.monitored', { count: config.nodes.filter((n) => n.monitor).length, total: config.nodes.length })}</p>{/if}

<style>
  .title { font-weight: 650; font-size: 15px; margin: 0 0 12px; }
  h3 { margin: 0 0 8px; }
  ul { list-style: none; margin: 0; padding-left: 22px; border-left: 1px dashed var(--line); }
  ul.tree { padding-left: 0; border: 0; }
  li { margin: 6px 0; font-size: 13px; }
  .ic { display: inline-block; width: 15px; height: 15px; vertical-align: -3px; color: var(--muted); margin-right: 4px; }
  .ic :global(svg) { width: 100%; height: 100%; }
  code { font-family: ui-monospace, Menlo, monospace; font-size: 11.5px; color: var(--muted); margin-left: 6px; }
  .tag.ts { color: var(--accent); border-color: var(--accent); }
  .tag { font-size: 10.5px; border: 1px solid var(--line); border-radius: 10px; padding: 1px 7px; margin-left: 6px; color: var(--muted); }
</style>
