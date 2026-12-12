<script>
  import { t } from '../lib/i18n.svelte.js';
  import LanguageSwitcher from './LanguageSwitcher.svelte';

  /** live: null = not polling (yet), true = last status fetch ok, false = API unreachable */
  let { title = 'LuNeta', live = null, time = '', polling = false, children } = $props();
</script>

<header>
  <h1>{title}</h1>
  <span class="sub">{t('app.tagline')}</span>
  <span class="right">
    {#if polling}
      <span class="snap" aria-live="polite">
        {#if live === true}<b>● {t('app.live')}</b> · {time}
        {:else if live === false}<span class="off">{t('app.offline')}</span>
        {:else}{t('app.connecting')}{/if}
      </span>
    {/if}
    {@render children?.()}
    <LanguageSwitcher />
  </span>
</header>

<style>
  header {
    padding: 14px 24px; border-bottom: 1px solid var(--line);
    display: flex; flex-wrap: wrap; align-items: center; gap: 8px 18px;
  }
  h1 { font-size: 18px; margin: 0; font-weight: 650; }
  .sub { color: var(--muted); font-size: 12.5px; }
  .right { margin-left: auto; display: inline-flex; align-items: center; gap: 16px; }
  .snap { color: var(--muted); font-size: 12px; }
  .snap b { color: var(--green); font-weight: 600; }
  .off { color: var(--red); }
</style>
