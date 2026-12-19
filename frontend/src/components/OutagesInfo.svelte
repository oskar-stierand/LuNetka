<script>
  // Repeated outages of one device in its detail drawer (phase 6; backend/outages.py):
  // what LuNetka's rules found over the last 7 days and the latest outages. Shown only
  // when a rule found something. "Explain with AI" asks the assistant, which reads the
  // same data with its get_outages tool; the rules decide, the AI only explains.
  import { api } from '../lib/api.js';
  import { locale, t } from '../lib/i18n.svelte.js';
  import { findingKey, findingParams } from '../lib/review.js';
  import { dur } from '../lib/summary.js';

  /** nodeId; nameOf(id); onexplain(id): open the assistant about this device, or null */
  let { nodeId, nameOf = (id) => id, onexplain = null } = $props();

  let rep = $state(null);
  $effect(() => {
    const id = nodeId;
    let alive = true;
    rep = null;
    api.outages(id).then((r) => { if (alive) rep = r; }, () => {});
    return () => { alive = false; };
  });

  const ctx = $derived({ nameOf, t, num: (n) => n.toLocaleString(locale()), locale: locale() });
  const when = (ts) => new Intl.DateTimeFormat(locale(), { weekday: 'short', day: 'numeric', month: 'numeric',
    hour: '2-digit', minute: '2-digit' }).format(new Date(ts * 1000));
</script>

{#if rep?.findings?.length}
  <section class="outages">
    <div class="k">{t('outages.title')}</div>
    {#each rep.findings as f, i (i)}
      <p class={f.severity}>{t(findingKey(f), findingParams(f, ctx))}</p>
    {/each}
    {#if rep.episodes?.length}
      <details>
        <summary>{t('outages.latest', { count: rep.episodes.length })}</summary>
        <ul>
          {#each rep.episodes.slice(0, 10) as ep (ep.start)}
            <li><span>{when(ep.start)}</span>
              <span class="d">{ep.duration_s != null ? dur(ep.duration_s, locale()) : t('outages.ongoing')}</span></li>
          {/each}
        </ul>
      </details>
    {/if}
    {#if onexplain}
      <button class="btn secondary small" type="button" onclick={() => onexplain(nodeId)}>✦ {t('outages.explain')}</button>
    {/if}
  </section>
{/if}

<style>
  .outages { margin: 12px 0; padding: 10px 12px; border: 1px solid var(--line); border-left: 3px solid var(--amber);
    border-radius: 8px; background: var(--bg); }
  .k { color: var(--muted); font-size: 11.5px; text-transform: uppercase; letter-spacing: 0.4px; margin-bottom: 4px; }
  p { margin: 4px 0; font-size: 13px; line-height: 1.5; }
  p.info { color: var(--muted); }
  details { margin: 6px 0; font-size: 12.5px; }
  summary { cursor: pointer; color: var(--accent); }
  ul { list-style: none; margin: 6px 0 0; padding: 0; }
  li { display: flex; justify-content: space-between; padding: 2px 0; border-bottom: 1px solid var(--line); }
  .d { color: var(--muted); }
  .btn { margin-top: 6px; }
</style>
