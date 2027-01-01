<script>
  // Used by the wizard (values kept locally, saved at the end) and by Settings.
  // `secrets` shape: {home_assistant: {url, token}, truenas: {url, api_key, verify_tls}}
  // `stored` (optional): masked state from /api/admin/secrets ({token_set, api_key_set}).
  import { api } from '../lib/api.js';
  import Help from './Help.svelte';
  import { t } from '../lib/i18n.svelte.js';
  import TestButton from './TestButton.svelte';

  let { secrets = $bindable(), stored = null } = $props();

  // Another server than the saved one: the saved key is not sent there (the backend
  // refuses, and forgets it on save), so say that it has to be typed again.
  function origin(u) {
    const x = String(u || '').trim();
    try { return x ? new URL(/^[a-z][a-z0-9+.-]*:\/\//i.test(x) ? x : `https://${x}`).origin.toLowerCase() : ''; } catch { return x.toLowerCase(); }
  }
  const moved = (saved, typed, set, value) => !!set && !value && !!origin(saved) && !!String(typed || '').trim() && origin(saved) !== origin(typed);

  const testHA = () => api.testIntegration({ integration: 'home_assistant',
    url: secrets.home_assistant.url, token: secrets.home_assistant.token || undefined });
  const testUnifi = () => api.testIntegration({ integration: 'unifi', url: secrets.unifi.url,
    token: secrets.unifi.api_key || undefined, username: secrets.unifi.username || undefined,
    password: secrets.unifi.password || undefined, site: secrets.unifi.site || undefined,
    verify_tls: secrets.unifi.verify_tls });
  const testPG = () => api.testIntegration({ integration: 'pangolin', url: secrets.pangolin.url, org: secrets.pangolin.org,
    token: secrets.pangolin.api_key || undefined, verify_tls: secrets.pangolin.verify_tls });
  const testTN = () => api.testIntegration({ integration: 'truenas', url: secrets.truenas.url,
    token: secrets.truenas.api_key || undefined, verify_tls: secrets.truenas.verify_tls });
</script>

<div class="box">
  <h3>Home Assistant</h3>
  <p class="hint">{t('integrations.ha_hint')}</p>
  <div class="grid2">
    <label class="field"><span>{t('integrations.url')}</span>
      <input class="input" bind:value={secrets.home_assistant.url} placeholder="http://homeassistant.local:8123" /></label>
    <label class="field"><span>{t('integrations.ha_token')}</span>
      <input class="input" type="password" bind:value={secrets.home_assistant.token} autocomplete="off"
        placeholder={stored?.home_assistant?.token_set ? t('integrations.keep') : ''} /></label>
  </div>
  {#if moved(stored?.home_assistant?.url, secrets.home_assistant.url, stored?.home_assistant?.token_set, secrets.home_assistant.token)}<p class="warn">{t('integrations.reenter')}</p>{/if}
  <TestButton run={testHA} disabled={!secrets.home_assistant.url} />
</div>

<div class="box">
  <h3>TrueNAS</h3>
  <p class="hint">{t('integrations.tn_hint')}</p>
  <div class="grid2">
    <label class="field"><span>{t('integrations.url')}</span>
      <input class="input" bind:value={secrets.truenas.url} placeholder="https://truenas.local" /></label>
    <label class="field"><span>{t('integrations.tn_key')}</span>
      <input class="input" type="password" bind:value={secrets.truenas.api_key} autocomplete="off"
        placeholder={stored?.truenas?.api_key_set ? t('integrations.keep') : ''} /></label>
  </div>
  {#if moved(stored?.truenas?.url, secrets.truenas.url, stored?.truenas?.api_key_set, secrets.truenas.api_key)}<p class="warn">{t('integrations.reenter')}</p>{/if}
  <label class="check"><input type="checkbox" bind:checked={secrets.truenas.verify_tls} />{t('integrations.verify_tls')}</label>
  <p class="hint tls">{t('integrations.tn_verify_hint')}</p>
  <div><TestButton run={testTN} disabled={!secrets.truenas.url} /></div>
</div>

{#if secrets.pangolin}
  <div class="box">
    <h3>Pangolin</h3>
    <p class="hint">{t('integrations.pg_hint')}</p>
    <div class="grid2">
      <label class="field"><span>{t('integrations.url')}</span>
        <input class="input" bind:value={secrets.pangolin.url} placeholder="https://pangolin.example.com" /></label>
      <label class="field"><span>{t('integrations.pg_org')}</span>
        <input class="input" bind:value={secrets.pangolin.org} autocomplete="off" /></label>
      <label class="field"><span>{t('integrations.tn_key')}</span>
        <input class="input" type="password" bind:value={secrets.pangolin.api_key} autocomplete="off"
          placeholder={stored?.pangolin?.api_key_set ? t('integrations.keep') : ''} /></label>
    </div>
    {#if moved(stored?.pangolin?.url, secrets.pangolin.url, stored?.pangolin?.api_key_set, secrets.pangolin.api_key)}<p class="warn">{t('integrations.reenter')}</p>{/if}
    <p class="hint">{t('integrations.pg_url_hint')}</p>
    <label class="check"><input type="checkbox" bind:checked={secrets.pangolin.verify_tls} />{t('integrations.verify_tls')}</label>
    <div><TestButton run={testPG} disabled={!secrets.pangolin.url || !secrets.pangolin.org} /></div>
  </div>
{/if}

{#if secrets.snmp}
  <div class="box">
    <h3>SNMP<Help term="snmp" /></h3>
    <p class="hint">{t('integrations.snmp_hint')}</p>
    <label class="field"><span>{t('integrations.snmp_community')}</span>
      <input class="input" type="password" bind:value={secrets.snmp.community} autocomplete="off"
        placeholder={stored?.snmp?.community_set ? t('integrations.keep') : 'public'} /></label>
  </div>
{/if}

{#if secrets.unifi}
  <div class="box">
    <h3>UniFi Controller</h3>
    <p class="hint">{t('integrations.unifi_hint')}</p>
    <div class="grid2">
      <label class="field"><span>{t('integrations.url')}</span>
        <input class="input" bind:value={secrets.unifi.url} placeholder="https://192.168.1.1" /></label>
      <label class="field"><span>{t('integrations.unifi_site')}</span>
        <input class="input" bind:value={secrets.unifi.site} placeholder="default" /></label>
      <label class="field"><span>{t('integrations.unifi_key')}</span>
        <input class="input" type="password" bind:value={secrets.unifi.api_key} autocomplete="off"
          placeholder={stored?.unifi?.api_key_set ? t('integrations.keep') : ''} /></label>
      <span></span>
      <label class="field"><span>{t('integrations.unifi_user')}</span>
        <input class="input" bind:value={secrets.unifi.username} autocomplete="off" /></label>
      <label class="field"><span>{t('integrations.unifi_password')}</span>
        <input class="input" type="password" bind:value={secrets.unifi.password} autocomplete="new-password"
          placeholder={stored?.unifi?.password_set ? t('integrations.keep') : ''} /></label>
    </div>
    {#if moved(stored?.unifi?.url, secrets.unifi.url, stored?.unifi?.api_key_set || stored?.unifi?.password_set, secrets.unifi.api_key || secrets.unifi.password)}<p class="warn">{t('integrations.reenter')}</p>{/if}
    <p class="hint">{t('integrations.unifi_account_hint')}</p>
    <label class="check"><input type="checkbox" bind:checked={secrets.unifi.verify_tls} />{t('integrations.verify_tls')}</label>
    <div><TestButton run={testUnifi} disabled={!secrets.unifi.url} /></div>
  </div>
{/if}

<style>
  h3 { margin: 0 0 4px; }
  .tls { margin: 0 0 8px 24px; }
  .warn { border: 1px solid var(--amber); color: var(--amber); border-radius: 8px; padding: 7px 12px; font-size: 12.5px; margin: 0 0 10px; }
</style>
