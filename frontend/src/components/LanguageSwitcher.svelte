<script>
  import { i18n, LANGUAGES, setLanguage, t } from '../lib/i18n.svelte.js';
</script>

<label class="lang">
  <span class="sr-only">{t('language.label')}</span>
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" aria-hidden="true">
    <circle cx="12" cy="12" r="9" /><path d="M3 12h18M12 3c3 3 3 15 0 18M12 3c-3 3-3 15 0 18" />
  </svg>
  <select value={i18n.lang} onchange={(e) => setLanguage(e.currentTarget.value)} aria-label={t('language.label')}>
    {#each LANGUAGES as l (l.code)}
      <option value={l.code}>{l.name}</option>
    {/each}
  </select>
</label>

<style>
  .lang { display: inline-flex; align-items: center; gap: 6px; color: var(--muted); }
  .lang svg { width: 15px; height: 15px; }
  select {
    background: var(--panel2); color: var(--text); border: 1px solid var(--line);
    border-radius: 8px; padding: 4px 8px; font: inherit; font-size: 12.5px; cursor: pointer;
  }
  select:focus-visible { outline: 2px solid var(--accent); outline-offset: 1px; }
</style>
