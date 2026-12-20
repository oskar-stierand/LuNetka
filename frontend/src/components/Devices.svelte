<script>
  // The device list (#/devices): every monitored device under its location, in the
  // map's order, with its history chart (latency and state) over one range for the
  // whole page (24 h / 7 d / 30 d, remembered in this browser). A device's name opens
  // the map with its detail (#/?node=<id>). Network elements without a check have no
  // history: they are named at the end of their location. Pure logic: lib/devices.js.
  import { t } from '../lib/i18n.svelte.js';
  import { RANGES } from '../lib/history.js';
  import { stateCounts } from '../lib/sites.js';
  import { deviceGroups, nodeLink, queue, readRange, writeRange } from '../lib/devices.js';
  import DeviceRow from './DeviceRow.svelte';

  // nodes: config nodes (array); sites: config sites; status: /api/status
  let { nodes = [], sites = [], status = {}, onclose } = $props();

  const storage = typeof localStorage === 'undefined' ? null : localStorage;
  let range = $state(readRange(storage));
  let query = $state('');
  const requests = queue(4); // history requests in flight at once, for the whole page

  function pick(r) {
    range = r;
    writeRange(storage, r);
  }

  const groups = $derived(deviceGroups(nodes, sites, query));
  const counts = $derived(stateCounts(nodes, status));
</script>

<main class="devpage">
  <div class="top">
    <h2>{t('devices.title')}</h2>
    {#if counts.total - counts.untracked}
      <span class="count">{t('devices.summary', { online: counts.online, total: counts.total - counts.untracked })}</span>
    {/if}
    <span class="spacer"></span>
    <button class="linkbtn" type="button" onclick={onclose}>← {t('devices.back_map')}</button>
  </div>

  <div class="tools">
    <input class="input search" type="search" bind:value={query} placeholder={t('devices.search')}
      aria-label={t('devices.search')} />
    <div class="ranges" role="group" aria-label={t('history.range')}>
      {#each RANGES as r (r)}
        <button type="button" class:active={range === r} aria-pressed={range === r} onclick={() => pick(r)}>
          {t(`history.range_${r}`)}</button>
      {/each}
    </div>
  </div>

  {#if !groups.length}
    <p class="empty">{query.trim() ? t('devices.empty') : t('devices.none')}</p>
  {/if}

  {#if groups.some((g) => g.rows.length)}
    <div class="cols" aria-hidden="true">
      <span>{t('devices.col_device')}</span><span>{t('history.chart')}</span>
      <span class="r">{t('history.availability')} {t(`history.range_${range}`)}</span><span class="r">{t('devices.col_now')}</span>
    </div>
  {/if}

  {#each groups as g (g.id)}
    <section>
      <h3>{g.name ?? t('devices.other')} <small>{g.rows.length + g.quiet.length}</small></h3>
      {#if g.rows.length}
        <ul>
          {#each g.rows as n (n.id)}
            <DeviceRow node={n} status={status[n.id]} {range} href={nodeLink(n.id)} run={requests.run} />
          {/each}
        </ul>
      {/if}
      {#if g.quiet.length}
        <p class="quiet">
          <span title={t('state.static')}>{t('devices.quiet')}:</span>
          {#each g.quiet as n, i (n.id)}<a href={nodeLink(n.id)} title={t('devices.open_map')}>{n.name}</a>{i < g.quiet.length - 1 ? ', ' : ''}{/each}
        </p>
      {/if}
    </section>
  {/each}
</main>

<style>
  .devpage { max-width: 1100px; margin: 0 auto; padding: 8px 20px 40px; }
  .top { display: flex; align-items: center; gap: 10px; padding: 14px 0 0; flex-wrap: wrap; }
  h2 { font-size: 16px; margin: 0; }
  .count { color: var(--muted); font-size: 12.5px; }
  .spacer { flex: 1; }
  .linkbtn { border: 0; background: none; color: var(--accent); cursor: pointer; font: inherit; font-size: 12.5px; padding: 2px 4px; }
  .linkbtn:hover { text-decoration: underline; }
  .tools { display: flex; align-items: center; gap: 10px; margin: 12px 0 4px; flex-wrap: wrap; }
  .search { max-width: 320px; padding: 6px 10px; font-size: 13px; }
  .ranges { display: inline-flex; border: 1px solid var(--line); border-radius: 7px; overflow: hidden; margin-left: auto; }
  .ranges button { border: 0; background: none; color: var(--muted); font: inherit; font-size: 12.5px; padding: 5px 12px; cursor: pointer; }
  .ranges button + button { border-left: 1px solid var(--line); }
  .ranges button.active { background: var(--line); color: var(--text); }
  /* column titles: the same grid as DeviceRow */
  .cols {
    display: grid; grid-template-columns: minmax(170px, 250px) minmax(0, 1fr) 108px 78px; gap: 16px;
    padding: 10px 13px 0; color: var(--muted); font-size: 11px;
  }
  .cols span { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .cols .r { text-align: right; }
  h3 { font-size: 12px; margin: 18px 0 8px; color: var(--muted); text-transform: uppercase; letter-spacing: 0.4px; font-weight: 600; }
  h3 small { font-weight: 400; margin-left: 4px; }
  ul { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 6px; }
  .quiet { color: var(--muted); font-size: 12px; margin: 8px 2px 0; line-height: 1.6; }
  .quiet a { color: var(--text); text-decoration: none; }
  .quiet a:hover { color: var(--accent); text-decoration: underline; }
  .empty { color: var(--muted); margin: 24px 0; }

  @media (max-width: 760px) {
    .devpage { padding: 4px 12px 32px; }
    .search { max-width: none; flex: 1 1 180px; }
    .cols { display: none; }
  }
</style>
