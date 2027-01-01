<script>
  import { t } from '../lib/i18n.svelte.js';
  import { statusText } from '../lib/status.js';

  // layer: status[id].pangolin (backend/pangolin.py). The names and the published resources
  // are there only for a logged-in user. server: the Pangolin node itself: what runs on
  // that server (`here`), and what belongs to no device on the map.
  let { layer, server = false } = $props();

  const groups = $derived([
    ['drawer.pangolin_published', (layer.resources || []).filter((r) => !server || r.here)],
    ['drawer.pangolin_unmatched', (layer.resources || []).filter((r) => server && !r.here)],
  ].filter(([, list]) => list.length));

  const DOTS = { healthy: 'online', unhealthy: 'down', unknown: 'static' };
  const where = (r) => r.domain || (r.port ? `:${r.port}` : r.name);
  // a domain to open; a wildcard or a raw TCP/UDP port is only named
  const href = (r) => (r.domain && !r.domain.includes('*') ? `${r.ssl ? 'https' : 'http'}://${r.domain}` : null);
</script>

{#if layer.state}
  <div class="row">
    <span class="k">Pangolin</span>
    <span class="badge"><span class="dot {layer.state}"></span>{statusText(layer)}</span>
  </div>
  {#if layer.site}<div class="row"><span class="k">{t('drawer.pangolin_site')}</span><span class="v">{layer.site}</span></div>{/if}
{/if}
{#each groups as [title, list] (title)}
  <div class="row head"><span class="k">{t(title)}</span></div>
  <ul>
    {#each list as r, i (i)}
      <li>
        <span class="dot {DOTS[r.health]}" title={t(`drawer.pangolin_health.${r.health}`)}></span>
        <span class="what">
          <span>{r.name}<span class="sr-only"> · {t(`drawer.pangolin_health.${r.health}`)}</span></span>
          {#if href(r)}<a href={href(r)} target="_blank" rel="noopener noreferrer">{where(r)}</a>
          {:else if where(r) !== r.name}<span class="mono">{where(r)}</span>{/if}
          <small class="mono">{r.targets.join(', ')}</small>
        </span>
      </li>
    {/each}
  </ul>
{/each}

<style>
  /* the drawer's rows (Drawer.svelte); its styles do not reach into this component */
  .row { display: flex; justify-content: space-between; gap: 12px; padding: 8px 0; border-bottom: 1px solid var(--line); font-size: 12.5px; }
  .k { color: var(--muted); }
  .v { text-align: right; }
  .badge { display: inline-flex; align-items: center; gap: 6px; font-size: 12px; text-align: right; }
  .row.head { border-bottom: 0; }
  ul { list-style: none; margin: 0 0 8px; padding: 0; font-size: 12.5px; }
  li { display: flex; gap: 8px; padding: 4px 0; }
  li .dot { margin-top: 5px; flex: none; }
  .what { display: flex; flex-direction: column; min-width: 0; overflow-wrap: anywhere; }
  a { color: var(--accent); }
  small { color: var(--muted); }
</style>
