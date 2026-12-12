<script>
  import { onMount } from 'svelte';
  import { api, ApiError } from '../lib/api.js';
  import { t } from '../lib/i18n.svelte.js';

  /** mode: 'login' | 'create' (first admin password for an existing config) */
  let { mode = 'login', min = 8, ondone, oncancel } = $props();

  let password = $state('');
  let confirm = $state('');
  let error = $state('');
  let busy = $state(false);
  let input;

  onMount(() => input?.focus());

  async function submit(e) {
    e.preventDefault();
    error = '';
    if (mode === 'create') {
      if (password.length < min) return (error = t('wizard.password.too_short', { min }));
      if (password !== confirm) return (error = t('wizard.password.mismatch'));
    }
    busy = true;
    try {
      if (mode === 'create') await api.setupPassword(password);
      else await api.login(password);
      ondone?.();
    } catch (err) {
      if (err instanceof ApiError && err.status === 429) error = t('login.too_many', { seconds: err.body.retry_after });
      else if (err instanceof ApiError && err.status === 401) error = t('login.wrong');
      else error = t('app.api_error');
    } finally {
      busy = false;
    }
  }
</script>

<form class="panel narrow" onsubmit={submit}>
  <h2>{mode === 'create' ? t('login.create_title') : t('login.title')}</h2>
  <p class="lead">{mode === 'create' ? t('login.create_lead', { min }) : t('login.lead')}</p>
  <label class="field">
    <span>{t('login.password')}</span>
    <input class="input" type="password" bind:this={input} bind:value={password} autocomplete={mode === 'create' ? 'new-password' : 'current-password'} />
  </label>
  {#if mode === 'create'}
    <label class="field">
      <span>{t('wizard.password.confirm')}</span>
      <input class="input" type="password" bind:value={confirm} autocomplete="new-password" />
    </label>
  {/if}
  {#if error}<p class="problems" role="alert">{error}</p>{/if}
  <div class="actions">
    {#if oncancel}<button class="btn secondary" type="button" onclick={oncancel}>{t('common.cancel')}</button>{/if}
    <span class="spacer"></span>
    <button class="btn" type="submit" disabled={busy || !password}>{mode === 'create' ? t('common.save') : t('login.submit')}</button>
  </div>
</form>
