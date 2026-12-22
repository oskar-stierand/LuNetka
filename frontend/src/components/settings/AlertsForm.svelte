<script>
  // The Alerts tab in Settings. Rules, the HA service and which devices alert are part
  // of the config (`draft.alerts`, saved with Settings' Save button); channel addresses
  // and tokens go to secrets.yaml with this tab's own "Save channels" button.
  import { api } from '../../lib/api.js';
  import { LANGUAGES, t } from '../../lib/i18n.svelte.js';
  import { ALERT_CHANNELS, cleanAlerts, downAfterSeconds, monitoredNodes, secretsPayload, setChannel, setNodeAlert }
    from '../../lib/alerts.js';
  import TestButton from '../TestButton.svelte';

  let { draft = $bindable(), stored = $bindable(), onchange } = $props();

  const a = $derived(draft.alerts);
  const monitored = $derived(monitoredNodes(draft.nodes));
  const langName = (code) => LANGUAGES.find((l) => l.code === code)?.name || code;
  const haReady = $derived(!!(stored?.home_assistant?.url && stored?.home_assistant?.token_set));
  const st = $derived(stored?.alerts || {});

  let form = $state({ ntfy: { url: '', token: '' }, telegram: { bot_token: '', chat_id: '' }, webhook: { url: '' } });
  let msg = $state('');
  let msgOk = $state(false);

  // the saved (non-secret) values are shown in the fields
  let filled = false;
  $effect(() => {
    if (filled || !stored?.alerts) return;
    filled = true;
    form.ntfy.url = stored.alerts.ntfy?.url || '';
    form.telegram.chat_id = stored.alerts.telegram?.chat_id || '';
  });

  function set(key, value) {
    draft.alerts[key] = value;
    onchange?.();
  }

  const toggleChannel = (ch, on) => set('channels', setChannel(a.channels, ch, on));
  const toggleNode = (id, on) => set('exclude', setNodeAlert(a.exclude, draft.nodes, id, on));

  async function saveChannels(clear = []) {
    msg = '';
    try {
      stored = await api.saveSecrets({ alerts: secretsPayload($state.snapshot(form), clear) });
      form.ntfy.token = '';
      form.telegram.bot_token = '';
      form.webhook.url = '';
      msgOk = true;
      msg = t('settings.saved');
    } catch {
      msgOk = false;
      msg = t('app.api_error');
    }
  }

  const test = (channel) => () => {
    const s = $state.snapshot(form);
    return api.testAlert({ channel, alerts: cleanAlerts($state.snapshot(draft.alerts), draft.nodes), secrets: s });
  };
</script>

<p class="hint">{t('alerts.hint')}</p>
{#if !a.channels.length}<p class="badge">{t('alerts.off')}</p>{/if}

<div class="box">
  <h3>{t('alerts.rules')}</h3>
  <div class="grid2">
    <label class="field"><span>{t('alerts.failures')}</span>
      <input class="input" type="number" min="1" max="20" value={a.failures}
        onchange={(e) => set('failures', Math.min(20, Math.max(1, Math.round(Number(e.currentTarget.value)) || 3)))} />
      <small>{t('alerts.failures_hint', { seconds: draft.refresh_seconds, total: downAfterSeconds(a.failures, draft.refresh_seconds) })}</small></label>
    <label class="field"><span>{t('alerts.language')}</span>
      <select class="input" value={a.language || ''} onchange={(e) => set('language', e.currentTarget.value || null)}>
        <option value="">{t('alerts.language_default', { language: langName(draft.language) })}</option>
        {#each LANGUAGES as l (l.code)}<option value={l.code}>{l.name}</option>{/each}
      </select></label>
  </div>
  <label class="check"><input type="checkbox" checked={a.recovery} onchange={(e) => set('recovery', e.currentTarget.checked)} />{t('alerts.recovery')}</label>
  <label class="check"><input type="checkbox" checked={a.reboot !== false} onchange={(e) => set('reboot', e.currentTarget.checked)} />{t('alerts.reboot')}</label>
  <label class="check"><input type="checkbox" checked={!!a.weekly_summary} onchange={(e) => set('weekly_summary', e.currentTarget.checked)} />{t('alerts.weekly_summary')}</label>
  <p class="hint">{t('alerts.weekly_summary_hint')}</p>
</div>

<h3>{t('alerts.channels')}</h3>
<p class="hint">{t('alerts.channels_hint')}</p>

{#each ALERT_CHANNELS as ch (ch)}
  <div class="box" class:on={a.channels.includes(ch)}>
    <label class="check head"><input type="checkbox" checked={a.channels.includes(ch)}
      onchange={(e) => toggleChannel(ch, e.currentTarget.checked)} /><b>{t(`alerts.channel.${ch}`)}</b></label>
    <p class="hint">{t(`alerts.${ch}_hint`)}</p>
    {#if ch === 'ntfy'}
      <div class="grid2">
        <label class="field"><span>{t('alerts.ntfy_url')}</span>
          <input class="input" bind:value={form.ntfy.url} placeholder="https://ntfy.sh/my-secret-topic" autocomplete="off" /></label>
        <label class="field"><span>{t('alerts.ntfy_token')}</span>
          <input class="input" type="password" bind:value={form.ntfy.token} autocomplete="off"
            placeholder={st.ntfy?.token_set ? t('integrations.keep') : ''} /></label>
      </div>
    {:else if ch === 'telegram'}
      <div class="grid2">
        <label class="field"><span>{t('alerts.bot_token')}</span>
          <input class="input" type="password" bind:value={form.telegram.bot_token} autocomplete="off"
            placeholder={st.telegram?.bot_token_set ? t('integrations.keep') : '123456:ABC…'} /></label>
        <label class="field"><span>{t('alerts.chat_id')}</span>
          <input class="input" bind:value={form.telegram.chat_id} autocomplete="off" /></label>
      </div>
    {:else if ch === 'home_assistant'}
      {#if !haReady}<p class="badge">{t('alerts.ha_missing')}</p>{/if}
      <label class="field"><span>{t('alerts.ha_service')}</span>
        <input class="input" value={a.ha_service || ''} placeholder="notify.mobile_app_my_phone"
          oninput={(e) => set('ha_service', e.currentTarget.value.trim() || null)} /></label>
    {:else}
      <label class="field"><span>{t('alerts.webhook_url')}</span>
        <input class="input" type="password" bind:value={form.webhook.url} autocomplete="off"
          placeholder={st.webhook?.url_set ? t('alerts.webhook_saved', { hint: st.webhook.url_hint || '' }) : 'https://…'} /></label>
    {/if}
    <div class="row">
      <TestButton run={test(ch)} label={t('alerts.send_test')} />
      <span class="spacer"></span>
      {#if ch === 'ntfy' && st.ntfy?.token_set}
        <button class="btn link small" type="button" onclick={() => saveChannels(['ntfy.token'])}>{t('alerts.clear_token')}</button>{/if}
      {#if ch === 'telegram' && st.telegram?.bot_token_set}
        <button class="btn link small" type="button" onclick={() => saveChannels(['telegram.bot_token'])}>{t('alerts.clear_token')}</button>{/if}
      {#if ch === 'webhook' && st.webhook?.url_set}
        <button class="btn link small" type="button" onclick={() => saveChannels(['webhook.url'])}>{t('alerts.clear_url')}</button>{/if}
    </div>
  </div>
{/each}

<label class="check"><input type="checkbox" checked={a.verify_tls} onchange={(e) => set('verify_tls', e.currentTarget.checked)} />{t('integrations.verify_tls')}</label>
<div class="actions">
  <span class="hint">{t('alerts.save_hint')}</span>
  <span class="spacer"></span>
  {#if msg}<span class={msgOk ? 'ok-msg' : 'problems'}>{msg}</span>{/if}
  <button class="btn" type="button" onclick={() => saveChannels()}>{t('alerts.save_channels')}</button>
</div>

<h3>{t('alerts.devices')}</h3>
<p class="hint">{t('alerts.devices_hint')}</p>
{#if !monitored.length}
  <p class="hint">{t('alerts.no_devices')}</p>
{:else}
  <div class="row">
    <button class="btn link small" type="button" onclick={() => set('exclude', [])}>{t('alerts.all')}</button>
    <button class="btn link small" type="button" onclick={() => set('exclude', monitored.map((n) => n.id))}>{t('alerts.none')}</button>
  </div>
  <div class="nodes">
    {#each monitored as n (n.id)}
      <label class="check"><input type="checkbox" checked={!a.exclude.includes(n.id)}
        onchange={(e) => toggleNode(n.id, e.currentTarget.checked)} />{n.name}</label>
    {/each}
  </div>
{/if}

<style>
  h3 { margin: 18px 0 4px; }
  .box h3 { margin-top: 0; }
  .box.on { border-color: var(--accent); }
  .head { margin: 0 0 2px; }
  .badge { font-size: 12.5px; color: var(--amber); }
  .row { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
  .spacer { flex: 1; }
  .nodes { display: grid; grid-template-columns: repeat(auto-fill, minmax(200px, 1fr)); gap: 0 14px; }
  .nodes .check { margin: 4px 0; }
</style>
