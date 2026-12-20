<script>
  // A password field with a show / hide button and a Caps Lock warning.
  import { capsLockOn } from '../lib/access.js';
  import { t } from '../lib/i18n.svelte.js';

  let { value = $bindable(''), label, autocomplete = 'current-password', autofocus = false, id = undefined } = $props();

  let shown = $state(false);
  let caps = $state(false);
  let input = $state();

  $effect(() => {
    if (autofocus) input?.focus();
  });

  const keys = (e) => (caps = capsLockOn(e));
</script>

<label class="field">
  <span>{label}</span>
  <span class="wrap">
    <input class="input" {id} type={shown ? 'text' : 'password'} bind:this={input} bind:value {autocomplete}
      spellcheck="false" autocapitalize="off" onkeydown={keys} onkeyup={keys} onblur={() => (caps = false)} />
    <button class="eye" type="button" onclick={() => (shown = !shown)}
      aria-label={shown ? t('login.hide_password') : t('login.show_password')} title={shown ? t('login.hide_password') : t('login.show_password')}
      aria-pressed={shown}>
      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
        <path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12z" /><circle cx="12" cy="12" r="3" />
        {#if shown}<path d="M4 20L20 4" />{/if}
      </svg>
    </button>
  </span>
  {#if caps}<small class="caps" role="status">⇪ {t('login.caps_lock')}</small>{/if}
</label>

<style>
  .wrap { position: relative; display: block; }
  .wrap .input { width: 100%; padding-right: 40px; box-sizing: border-box; }
  .eye {
    position: absolute; right: 4px; top: 50%; transform: translateY(-50%); background: none; border: 0;
    color: var(--muted); padding: 6px; border-radius: 6px; cursor: pointer; display: flex;
  }
  .eye:hover, .eye[aria-pressed='true'] { color: var(--text); }
  .eye:focus-visible { outline: 2px solid var(--accent); }
  .field .caps { color: var(--amber); }
</style>
