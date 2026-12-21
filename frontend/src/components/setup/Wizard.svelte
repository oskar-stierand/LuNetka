<script>
  import { untrack } from 'svelte';
  import { api, ApiError } from '../../lib/api.js';
  import { i18n, LANGUAGES, setLanguage, t } from '../../lib/i18n.svelte.js';
  import { issueText } from '../../lib/status.js';
  import { buildConfig, INTERNET_KINDS, newAnswers, newSite, stepProblems } from '../../lib/wizard.js';
  import IntegrationsForm from '../IntegrationsForm.svelte';
  import PasswordInput from '../PasswordInput.svelte';
  import SavePasswordNotice from '../SavePasswordNotice.svelte';
  import StepReview from './StepReview.svelte';
  import StepSite from './StepSite.svelte';
  import StepTailscale from './StepTailscale.svelte';

  /** auth: /api/auth response at the time the wizard opened; ondemo: show the demo network */
  let { auth, ondone, ondemo = null } = $props();

  // decided once when the wizard opens (setting the password must not remove the step);
  // in the Home Assistant panel HA has logged the admin in: the password (only for
  // the network address) can be set later in Settings → Access
  const needsPassword = untrack(() => !auth.password_set && !auth.ingress);
  const min = untrack(() => auth.min_password || 8);

  let answers = $state(newAnswers({ language: i18n.lang, siteName: '' }));
  let secrets = $state({ home_assistant: { url: '', token: '' }, truenas: { url: '', api_key: '', verify_tls: false } });
  let password = $state('');
  let confirm = $state('');
  let passwordDone = $state(false);
  let index = $state(0);
  let problems = $state([]);
  let busy = $state(false);
  // how to start: 'scan' (find devices, proposed map), 'import' (a backup), 'manual'
  let mode = $state('scan');
  let backup = $state(null); // {text, name, summary} | {name, issues}

  const namedSites = $derived(answers.sites.filter((s) => s.name.trim()));
  const steps = $derived([
    { id: 'welcome' },
    ...(needsPassword ? [{ id: 'password' }] : []),
    { id: 'start' },
    ...(mode === 'import' ? [{ id: 'import' }] : [
      { id: 'sites' },
      ...namedSites.map((site) => ({ id: 'site', site })),
      { id: 'tailscale' },
      { id: 'integrations' },
      { id: 'review' },
    ]),
  ]);
  const step = $derived(steps[Math.min(index, steps.length - 1)]);

  const labels = $derived({
    network: t('wizard.defaults.network'),
    site: t('wizard.defaults.site'),
    internet: t('wizard.defaults.internet'),
    router: t('wizard.defaults.router'),
    switch: t('wizard.defaults.switch'),
    ap: t('wizard.defaults.ap'),
    tailscale: 'Tailscale',
    internetKind: Object.fromEntries(INTERNET_KINDS.map((k) => [k, t(`wizard.internet.kinds.${k}`)])),
  });
  const config = $derived(step.id === 'review' ? buildConfig($state.snapshot(answers), labels) : null);
  // the proposed map of the location being set up (the "find devices" path)
  const preview = $derived.by(() => {
    if (step.id !== 'site' || mode !== 'scan') return null;
    const site = $state.snapshot(step.site);
    if (!site.router.address.trim() && !site.devices.length) return null;
    return buildConfig({ ...$state.snapshot(answers), sites: [site], tailscale: { enabled: false, devices: [] } }, labels);
  });
  const MODES = ['scan', 'import', 'manual'];

  async function pickBackup(e) {
    const file = e.currentTarget.files?.[0];
    e.currentTarget.value = '';
    problems = [];
    backup = null;
    if (!file) return;
    const text = await file.text();
    try {
      const res = await api.importConfig(text, false);
      backup = { text, name: file.name, summary: res.summary };
    } catch (err) {
      backup = { name: file.name, issues: err instanceof ApiError && err.issues.length ? err.issues.map(issueText) : [t('app.api_error')] };
    }
  }

  async function finishImport() {
    if (!backup?.summary) return (problems = [t('wizard.import.need_file')]);
    busy = true;
    try {
      await api.importConfig(backup.text, true);
      ondone?.();
    } catch (e) {
      problems = e instanceof ApiError && e.issues.length ? e.issues.map(issueText) : [t('app.api_error')];
    } finally {
      busy = false;
    }
  }

  function chooseLanguage(code) {
    setLanguage(code);
    answers.language = code;
  }

  async function next() {
    problems = stepProblems(step.id, answers, { password, confirm, min }).map((k) => t(k, { min }));
    if (problems.length) return;
    if (step.id === 'password' && !passwordDone) {
      busy = true;
      try {
        await api.setupPassword(password);
        passwordDone = true;
      } catch (e) {
        problems = [e instanceof ApiError && e.status === 409 ? t('wizard.password.already') : t('app.api_error')];
        return;
      } finally {
        busy = false;
      }
    }
    index += 1;
    window.scrollTo(0, 0);
  }

  function back() {
    problems = [];
    index = Math.max(0, index - 1);
    window.scrollTo(0, 0);
  }

  async function finish() {
    busy = true;
    problems = [];
    try {
      await api.saveConfig(config, 'wizard');
      const s = $state.snapshot(secrets);
      if (s.home_assistant.url || s.home_assistant.token || s.truenas.url || s.truenas.api_key) {
        await api.saveSecrets({
          home_assistant: { url: s.home_assistant.url, token: s.home_assistant.token || null },
          truenas: { url: s.truenas.url, api_key: s.truenas.api_key || null },
        });
      }
      ondone?.();
    } catch (e) {
      problems = e instanceof ApiError && e.issues.length ? e.issues.map(issueText) : [t('app.api_error')];
    } finally {
      busy = false;
    }
  }
</script>

<main class="panel">
  <p class="progress">{t('wizard.progress', { step: index + 1, total: steps.length })}</p>

  {#if step.id === 'welcome'}
    <h2>{t('setup.title')}</h2>
    <p class="lead">{t('setup.intro')} {t('wizard.welcome.lead')}</p>
    <div class="field">
      <span>{t('language.label')}</span>
      <div class="choices">
        {#each LANGUAGES as l (l.code)}
          <button type="button" class="choice" class:on={answers.language === l.code} onclick={() => chooseLanguage(l.code)}>{l.name}</button>
        {/each}
      </div>
    </div>
    <label class="field">
      <span>{t('wizard.welcome.name')}</span>
      <input class="input" bind:value={answers.title} placeholder={t('wizard.defaults.network')} />
      <small>{t('wizard.welcome.name_hint')}</small>
    </label>
    {#if ondemo}
      <div class="demo-offer">
        <span>{t('demo.wizard_hint')}</span>
        <button class="btn secondary small" type="button" onclick={ondemo}>{t('demo.view')}</button>
      </div>
    {/if}

  {:else if step.id === 'password'}
    <h2>{t('wizard.password.title')}</h2>
    <p class="lead">{t('wizard.password.lead', { min })}</p>
    {#if passwordDone}
      <p class="ok-msg">✓ {t('wizard.password.done')}</p>
    {:else}
      <PasswordInput bind:value={password} label={t('login.password')} autocomplete="new-password" />
      <PasswordInput bind:value={confirm} label={t('wizard.password.confirm')} autocomplete="new-password" />
    {/if}
    <SavePasswordNotice />

  {:else if step.id === 'start'}
    <h2>{t('wizard.start.title')}</h2>
    <p class="lead">{t('wizard.start.lead')}</p>
    <div class="modes" role="radiogroup" aria-label={t('wizard.start.title')}>
      {#each MODES as m (m)}
        <button type="button" class="mode" class:on={mode === m} role="radio" aria-checked={mode === m} onclick={() => (mode = m)}>
          <b>{t(`wizard.start.${m}`)}{#if m === 'scan'} <span class="rec">{t('wizard.start.recommended')}</span>{/if}</b>
          <small>{t(`wizard.start.${m}_hint`, { path: `${t('settings.title')} → ${t('settings.tabs.general')} → ${t('backup.export')}` })}</small>
        </button>
      {/each}
    </div>

  {:else if step.id === 'import'}
    <h2>{t('wizard.import.title')}</h2>
    <p class="lead">{t('wizard.import.lead')}</p>
    <label class="btn secondary file">{t('backup.import')}
      <input type="file" accept=".yaml,.yml,text/yaml" onchange={pickBackup} hidden /></label>
    {#if backup?.summary}
      <div class="box">
        <p><b>{backup.name}</b></p>
        <p>{t('backup.summary', backup.summary)}</p>
        {#if backup.summary.migrated}<p class="hint">{t('backup.migrated')}</p>{/if}
        <p class="hint">{t('wizard.import.secrets', { integrations: `${t('settings.title')} → ${t('settings.tabs.integrations')}` })}</p>
      </div>
    {:else if backup?.issues}
      <ul class="problems" role="alert"><li><b>{backup.name}</b></li>{#each backup.issues as p, i (i)}<li>{p}</li>{/each}</ul>
    {/if}

  {:else if step.id === 'sites'}
    <h2>{t('wizard.sites.title')}</h2>
    <p class="lead">{t('wizard.sites.lead')}</p>
    {#each answers.sites as s, i (s.key)}
      <div class="site-row">
        <input class="input" bind:value={s.name} placeholder={i === 0 ? t('wizard.sites.example1') : t('wizard.sites.example2')}
          aria-label={t('wizard.sites.name')} />
        {#if answers.sites.length > 1}
          <button class="btn link" type="button" onclick={() => answers.sites.splice(i, 1)}>{t('common.remove')}</button>
        {/if}
      </div>
    {/each}
    <button class="btn secondary small" type="button" onclick={() => answers.sites.push(newSite())}>+ {t('wizard.sites.add')}</button>

  {:else if step.id === 'site'}
    {@const si = answers.sites.indexOf(step.site)}
    <h2>{step.site.name}</h2>
    <p class="lead">{t('wizard.site.lead')}</p>
    {#key step.site.key}<StepSite bind:site={answers.sites[si]} scanFirst={mode === 'scan'} autostart={si === 0} />{/key}
    {#if preview}
      <h3>{t('wizard.scan.preview')}</h3>
      <p class="hint">{t('wizard.scan.preview_hint', { via: t('wizard.site.via') })}</p>
      <StepReview config={preview} compact />
    {/if}

  {:else if step.id === 'tailscale'}
    <h2>{t('wizard.tailscale.title')}</h2>
    <p class="lead">{t('wizard.tailscale.lead')}</p>
    <StepTailscale bind:tailscale={answers.tailscale} bind:sites={answers.sites} />

  {:else if step.id === 'integrations'}
    <h2>{t('wizard.integrations.title')}</h2>
    <p class="lead">{t('wizard.integrations.lead')}</p>
    <IntegrationsForm bind:secrets />

  {:else if step.id === 'review'}
    <h2>{t('wizard.review.title')}</h2>
    <p class="lead">{t('wizard.review.lead')}</p>
    <StepReview {config} />
  {/if}

  {#if problems.length}
    <ul class="problems" role="alert">{#each problems as p, i (i)}<li>{p}</li>{/each}</ul>
  {/if}

  <div class="actions">
    {#if index > 0}<button class="btn secondary" type="button" onclick={back} disabled={busy}>{t('common.back')}</button>{/if}
    <span class="spacer"></span>
    {#if step.id === 'review'}
      <button class="btn" type="button" onclick={finish} disabled={busy}>{t('wizard.review.save')}</button>
    {:else if step.id === 'import'}
      <button class="btn" type="button" onclick={finishImport} disabled={busy || !backup?.summary}>{t('wizard.import.apply')}</button>
    {:else}
      <button class="btn" type="button" onclick={next} disabled={busy}>{t('common.next')}</button>
    {/if}
  </div>
</main>

<style>
  .progress { color: var(--muted); font-size: 12px; margin: 0 0 10px; text-transform: uppercase; letter-spacing: 0.06em; }
  .site-row { display: flex; gap: 10px; align-items: center; margin-bottom: 10px; }
  .modes { display: flex; flex-direction: column; gap: 10px; }
  .mode { text-align: left; background: var(--panel2); border: 1px solid var(--line); border-radius: 10px; padding: 12px 14px;
    color: var(--text); cursor: pointer; display: flex; flex-direction: column; gap: 4px; font: inherit; }
  .mode.on { border-color: var(--accent); box-shadow: 0 0 0 1px var(--accent); }
  .mode small { color: var(--muted); font-size: 12.5px; }
  .rec { font-size: 11px; font-weight: 500; color: var(--accent); margin-left: 6px; }
  .file { display: inline-block; margin-bottom: 12px; }
  .demo-offer { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; margin-top: 18px; padding: 12px 14px;
    border: 1px dashed var(--line); border-radius: 10px; color: var(--muted); font-size: 13px; }
  .demo-offer span { flex: 1 1 220px; }
</style>
