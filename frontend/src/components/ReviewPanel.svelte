<script>
  // The network review (phase 6): findings of LuNetka's fixed rules
  // (backend/review.py), grouped by severity. Each affected device opens its
  // detail drawer. "Explain with AI" (only with the assistant on) hands the
  // findings to the assistant, which explains them; the review itself needs no AI.
  import { onMount } from 'svelte';
  import { api, ApiError } from '../lib/api.js';
  import { locale, t } from '../lib/i18n.svelte.js';
  import { findingDevices, findingKey, findingParams, groupFindings } from '../lib/review.js';

  /** nameOf(id); siteName(id); onselect(id): open the device drawer;
   *  onexplain: open the assistant with the review prompt, or null (no AI); onclose */
  let { nameOf = (id) => id, siteName = (id) => id, onselect, onexplain = null, onclose } = $props();

  let result = $state(null); // {checked_at, days, findings}
  let error = $state(null);
  let loading = $state(false);

  async function load() {
    loading = true;
    error = null;
    try {
      result = await api.review();
    } catch (e) {
      error = e instanceof ApiError && e.status === 401 ? t('assistant.login') : t('review.error');
    } finally {
      loading = false;
    }
  }

  onMount(load);

  const groups = $derived(groupFindings(result?.findings));
  const ctx = $derived({ nameOf, siteName, t, num: (n) => n.toLocaleString(locale()) });
  const checked = $derived(result?.checked_at ? new Date(result.checked_at * 1000).toLocaleTimeString(locale()) : null);
  const ICON = { problem: '●', warning: '▲', info: 'ℹ' };
</script>

<section class="review" aria-labelledby="review-title">
  <div class="top">
    <h3 id="review-title">{t('review.title')}</h3>
    <span class="spacer"></span>
    <button class="icon" type="button" onclick={load} disabled={loading} title={t('review.refresh')}
      aria-label={t('review.refresh')}>↻</button>
    <button class="close" type="button" onclick={onclose} aria-label={t('drawer.close')}>×</button>
  </div>
  <p class="lead">{t('review.intro', { days: result?.days ?? 7 })}
    {#if checked}<span class="when">{t('review.checked', { time: checked })}</span>{/if}</p>

  {#if error}
    <p class="err" role="alert">{error}</p>
  {:else if !result}
    <p class="lead">{t('review.loading')}</p>
  {:else if !groups.length}
    <div class="empty">
      <span class="ok" aria-hidden="true">✓</span>
      <div><b>{t('review.empty_title')}</b><p>{t('review.empty')}</p></div>
    </div>
  {:else}
    {#if onexplain}
      <div class="ai">
        <button class="btn small" type="button" onclick={onexplain}>✦ {t('review.explain')}</button>
        <span>{t('review.explain_hint')}</span>
      </div>
    {/if}
    {#each groups as g (g.severity)}
      <h4 class="sev {g.severity}"><span aria-hidden="true">{ICON[g.severity]}</span>
        {t(`review.severity.${g.severity}`)} <span class="n">{g.items.length}</span></h4>
      <ul>
        {#each g.items as f, i (i)}
          <li class={g.severity}>
            <p>{t(findingKey(f), findingParams(f, ctx))}</p>
            <div class="devs">
              {#each findingDevices(f) as id (id)}
                <button class="dev" type="button" onclick={() => onselect?.(id)}>{nameOf(id)}</button>
              {/each}
            </div>
          </li>
        {/each}
      </ul>
    {/each}
  {/if}
</section>

<style>
  .review {
    position: relative; margin: 10px 28px 0; padding: 14px 18px 16px; max-width: 720px; background: var(--panel2);
    border: 1px solid var(--line); border-radius: 10px;
  }
  .top { display: flex; align-items: center; gap: 4px; }
  h3 { font-size: 15px; margin: 0; }
  .spacer { flex: 1; }
  .icon, .close { border: 0; background: none; color: var(--muted); cursor: pointer; line-height: 1; padding: 4px 6px; }
  .icon { font-size: 17px; }
  .close { font-size: 22px; }
  .icon:hover, .close:hover { color: var(--text); }
  .icon:disabled { opacity: 0.4; cursor: default; }
  .lead { color: var(--muted); font-size: 12.5px; margin: 4px 0 10px; line-height: 1.5; }
  .when { white-space: nowrap; }
  .err { color: var(--red); font-size: 13px; }
  .ai { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; margin: 0 0 6px; }
  .ai span { color: var(--muted); font-size: 11.5px; }
  h4 { font-size: 12.5px; margin: 14px 0 6px; display: flex; align-items: center; gap: 6px; text-transform: uppercase; letter-spacing: 0.4px; }
  h4 .n { color: var(--muted); font-weight: 500; }
  h4.problem { color: var(--red); } h4.warning { color: var(--amber); } h4.info { color: var(--blue); }
  ul { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 8px; }
  li { background: var(--bg); border: 1px solid var(--line); border-left: 3px solid var(--blue); border-radius: 8px; padding: 8px 12px; }
  li.problem { border-left-color: var(--red); } li.warning { border-left-color: var(--amber); }
  li p { margin: 0; font-size: 13px; line-height: 1.5; }
  .devs { display: flex; flex-wrap: wrap; gap: 5px; margin-top: 6px; }
  .dev {
    border: 1px solid var(--line); background: var(--panel2); color: var(--accent); border-radius: 12px;
    padding: 2px 9px; font: inherit; font-size: 12px; cursor: pointer;
  }
  .dev:hover { border-color: var(--accent); }
  .empty { display: flex; gap: 12px; align-items: flex-start; padding: 6px 0 2px; }
  .empty .ok {
    flex: none; width: 30px; height: 30px; border-radius: 50%; display: grid; place-items: center;
    background: rgba(63, 185, 80, 0.15); color: var(--green); font-size: 16px; font-weight: 700;
  }
  .empty b { font-size: 13.5px; }
  .empty p { margin: 2px 0 0; color: var(--muted); font-size: 12.5px; }

  @media (max-width: 760px) {
    .review { margin: 8px 10px 0; padding: 12px 12px 14px; }
    .close { font-size: 26px; }
  }
</style>
