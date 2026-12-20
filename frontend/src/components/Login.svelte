<script>
  import { onDestroy } from 'svelte';
  import { api, ApiError } from '../lib/api.js';
  import { codeComplete, formatCodeInput, newPasswordProblems, secondsLeft, whereKey } from '../lib/access.js';
  import { t } from '../lib/i18n.svelte.js';
  import Logo from './Logo.svelte';
  import PasswordInput from './PasswordInput.svelte';
  import SavePasswordNotice from './SavePasswordNotice.svelte';

  /** mode: 'login' | 'create' (first admin password for an existing config)
   *  install: where the server runs (/api/auth), for the "Forgot password?" steps */
  let { mode = 'login', min = 8, install = 'manual', ondone, oncancel } = $props();

  // the login form, or the forgotten-password steps: 'ask' (explain, make a code) → 'code' (enter it)
  let view = $state('login');
  let reset = $state('ask');
  let password = $state('');
  let confirm = $state('');
  let remember = $state(true);
  let code = $state('');
  let file = $state('password-reset-code.txt');
  let error = $state('');
  let busy = $state(false);
  let lockedUntil = $state(0);
  let now = $state(Date.now());
  const timer = setInterval(() => (now = Date.now()), 1000);
  onDestroy(() => clearInterval(timer));
  const wait = $derived(secondsLeft(lockedUntil, now));

  function fail(err) {
    if (err instanceof ApiError && err.status === 429) {
      lockedUntil = Date.now() + (err.body.retry_after || 60) * 1000;
      error = '';
    } else if (err instanceof ApiError && err.status === 401) {
      error = t(view === 'reset' ? 'issue.reset_code_invalid' : 'login.wrong');
    } else if (err instanceof ApiError && err.issues.length) {
      error = t(`issue.${err.issues[0].code}`, err.issues[0]);
    } else error = t('app.api_error');
  }

  async function submit(e) {
    e.preventDefault();
    error = '';
    if (mode === 'create') {
      const p = newPasswordProblems(password, confirm, min);
      if (p.length) return (error = t(p[0], { min }));
    }
    busy = true;
    try {
      if (mode === 'create') await api.setupPassword(password);
      else await api.login(password, remember);
      ondone?.();
    } catch (err) {
      fail(err);
    } finally {
      busy = false;
    }
  }

  function forgot() {
    view = 'reset';
    reset = 'ask';
    error = '';
    password = confirm = '';
  }

  function back() {
    view = 'login';
    error = '';
    password = confirm = code = '';
  }

  async function makeCode() {
    error = '';
    busy = true;
    try {
      const r = await api.requestReset();
      file = r.file || file;
      reset = 'code';
    } catch (err) {
      fail(err);
    } finally {
      busy = false;
    }
  }

  async function submitReset(e) {
    e.preventDefault();
    error = '';
    if (!codeComplete(code)) return (error = t('login.reset.code_incomplete'));
    const p = newPasswordProblems(password, confirm, min);
    if (p.length) return (error = t(p[0], { min }));
    busy = true;
    try {
      await api.confirmReset(code, password);
      ondone?.();
    } catch (err) {
      fail(err);
    } finally {
      busy = false;
    }
  }
</script>

<div class="login">
  <div class="brand"><Logo size={48} /></div>

  {#if view === 'login' || mode === 'create'}
    <form class="panel narrow" onsubmit={submit}>
      <h2>{mode === 'create' ? t('login.create_title') : t('login.title')}</h2>
      <p class="lead">{mode === 'create' ? t('login.create_lead', { min }) : t('login.lead')}</p>
      <PasswordInput bind:value={password} label={mode === 'create' ? t('settings.new_password') : t('login.password')}
        autocomplete={mode === 'create' ? 'new-password' : 'current-password'} autofocus />
      {#if mode === 'create'}
        <PasswordInput bind:value={confirm} label={t('wizard.password.confirm')} autocomplete="new-password" />
        <SavePasswordNotice />
      {:else}
        <div class="row">
          <label class="check"><input type="checkbox" bind:checked={remember} />{t('login.remember')}</label>
          <button class="btn link" type="button" onclick={forgot}>{t('login.forgot')}</button>
        </div>
      {/if}
      {#if wait}<p class="problems" role="alert">{t('login.too_many', { seconds: wait })}</p>
      {:else if error}<p class="problems" role="alert">{error}</p>{/if}
      <div class="actions">
        {#if oncancel}<button class="btn secondary" type="button" onclick={oncancel}>{t('common.cancel')}</button>{/if}
        <span class="spacer"></span>
        <button class="btn" type="submit" disabled={busy || !password || wait > 0}>{mode === 'create' ? t('common.save') : t('login.submit')}</button>
      </div>
    </form>

  {:else if reset === 'ask'}
    <div class="panel narrow">
      <h2>{t('login.reset.title')}</h2>
      <p class="lead">{t('login.reset.lead')}</p>
      <ol class="steps">
        <li>{t('login.reset.step_make')}</li>
        <li>{t(whereKey(install), { file })}</li>
        <li>{t('login.reset.step_enter')}</li>
      </ol>
      <p class="hint">{t('login.reset.keeps')}</p>
      {#if error}<p class="problems" role="alert">{error}</p>{/if}
      <div class="actions">
        <button class="btn secondary" type="button" onclick={back}>{t('login.reset.back')}</button>
        <span class="spacer"></span>
        <button class="btn" type="button" onclick={makeCode} disabled={busy}>{t('login.reset.make')}</button>
      </div>
    </div>

  {:else}
    <form class="panel narrow" onsubmit={submitReset}>
      <h2>{t('login.reset.title')}</h2>
      <p class="ok-msg">✓ {t('login.reset.made')}</p>
      <p class="where">{t(whereKey(install), { file })}</p>
      <label class="field">
        <span>{t('login.reset.code')}</span>
        <input class="input code" value={code} oninput={(e) => (code = e.currentTarget.value = formatCodeInput(e.currentTarget.value))}
          placeholder="XXXX-XXXX" autocomplete="one-time-code" spellcheck="false" autocapitalize="characters" maxlength="9" />
        <small>{t('login.reset.code_hint')}
          <button class="btn link again" type="button" onclick={makeCode} disabled={busy}>{t('login.reset.again')}</button></small>
      </label>
      <PasswordInput bind:value={password} label={t('settings.new_password')} autocomplete="new-password" />
      <PasswordInput bind:value={confirm} label={t('wizard.password.confirm')} autocomplete="new-password" />
      <SavePasswordNotice />
      {#if wait}<p class="problems" role="alert">{t('login.too_many', { seconds: wait })}</p>
      {:else if error}<p class="problems" role="alert">{error}</p>{/if}
      <div class="actions">
        <button class="btn secondary" type="button" onclick={back}>{t('login.reset.back')}</button>
        <span class="spacer"></span>
        <button class="btn" type="submit" disabled={busy || !code || !password || wait > 0}>{t('login.reset.submit')}</button>
      </div>
    </form>
  {/if}
</div>

<style>
  .login { padding-top: 4vh; }
  .brand { display: flex; justify-content: center; }
  .login .panel { margin-top: 18px; }
  .row { display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; margin: -4px 0 4px; }
  .row .check { margin: 0; font-size: 13.5px; }
  .row .btn.link { font-size: 13.5px; }
  .steps { margin: 0 0 14px; padding-left: 20px; line-height: 1.55; font-size: 14px; }
  .steps li { margin-bottom: 8px; }
  .where { font-size: 14px; line-height: 1.55; margin: 6px 0 16px; padding: 10px 12px; border-radius: 8px; background: var(--panel2); }
  .code { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; letter-spacing: 2px; font-size: 16px; }
  .actions { gap: 10px; flex-wrap: wrap; }
  .again { font-size: 11.5px; margin-left: 4px; }
</style>
