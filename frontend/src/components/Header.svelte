<script>
  import { t } from '../lib/i18n.svelte.js';
  import LanguageSwitcher from './LanguageSwitcher.svelte';
  import Logo from './Logo.svelte';

  /** title: the network's name (centre); live: null = not polling (yet),
   *  true = last status fetch ok, false = API unreachable */
  let { title = '', live = null, time = '', polling = false, children } = $props();
</script>

<header>
  <a class="brand" href="#/" aria-label="LuNetka">
    <Logo size={30} />
    <span class="word">
      <b>Lu<span>Netka</span></b>
      <small>{t('app.claim')}</small>
    </span>
  </a>
  <h1 class="title">{title}</h1>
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
  /* brand left, network name centred, controls right */
  header {
    padding: 10px 24px; border-bottom: 1px solid var(--line);
    display: grid; grid-template-columns: 1fr auto 1fr; align-items: center; gap: 8px 18px;
  }
  .brand { display: inline-flex; align-items: center; gap: 10px; color: var(--text); text-decoration: none; justify-self: start; min-width: 0; }
  .word { display: flex; flex-direction: column; line-height: 1.15; min-width: 0; }
  .word b { font-size: 17px; font-weight: 750; letter-spacing: 0.2px; }
  .word b span {
    background: linear-gradient(90deg, #4aa8ff, #b36bff); -webkit-background-clip: text; background-clip: text; color: transparent;
  }
  .word small { color: var(--muted); font-size: 11px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .title { font-size: 18px; margin: 0; font-weight: 650; text-align: center; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: 40vw; }
  .right { justify-self: end; display: inline-flex; align-items: center; gap: 16px; }
  .snap { color: var(--muted); font-size: 12px; white-space: nowrap; }
  .snap b { color: var(--green); font-weight: 600; }
  .off { color: var(--red); }

  /* phone: brand + controls on the first row, network name centred below */
  @media (max-width: 760px) {
    /* the buttons wrap onto a second line instead of widening the page */
    header { grid-template-columns: auto minmax(0, 1fr); padding: 10px 14px; gap: 8px 10px; }
    .title { grid-column: 1 / -1; grid-row: 2; max-width: none; font-size: 17px; }
    .right { gap: 6px 10px; flex-wrap: wrap; justify-content: flex-end; min-width: 0; }
    .snap { display: none; }
    .word small { display: none; }
  }
</style>
