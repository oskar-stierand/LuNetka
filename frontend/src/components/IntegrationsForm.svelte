<script>
  // Used by the wizard (values kept locally, saved at the end) and by Settings.
  // `secrets` shape: {home_assistant: {url, token}, truenas: {url, api_key, verify_tls}}
  // `stored` (optional): masked state from /api/admin/secrets ({token_set, api_key_set}).
  import { api } from '../lib/api.js';
  import { t } from '../lib/i18n.svelte.js';
  import TestButton from './TestButton.svelte';

  let { secrets = $bindable(), stored = null } = $props();

  const testHA = () => api.testIntegration({ integration: 'home_assistant',
    url: secrets.home_assistant.url, token: secrets.home_assistant.token || undefined });
  const testUnifi = () => api.testIntegration({ integration: 'unifi', url: secrets.unifi.url,
    token: secrets.unifi.api_key || undefined, username: secrets.unifi.username || undefined,
    password: secrets.unifi.password || undefined, site: secrets.unifi.site || undefined,
    verify_tls: secrets.unifi.verify_tls });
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
  <label class="check"><input type="checkbox" bind:checked={secrets.truenas.verify_tls} />{t('integrations.verify_tls')}</label>
  <div><TestButton run={testTN} disabled={!secrets.truenas.url} /></div>
</div>

{#if secrets.snmp}
  <div class="box">
    <h3>SNMP</h3>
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
    <p class="hint">{t('integrations.unifi_account_hint')}</p>
    <label class="check"><input type="checkbox" bind:checked={secrets.unifi.verify_tls} />{t('integrations.verify_tls')}</label>
    <div><TestButton run={testUnifi} disabled={!secrets.unifi.url} /></div>
  </div>
{/if}

<style>
  h3 { margin: 0 0 4px; }
</style>
