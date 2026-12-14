<script>
  // The "AI assistant" box in Settings → Integrations. Everything here (on/off,
  // model, API key) lives in secrets.yaml, saved with this box's own button; the key
  // is never sent back to the browser (`stored.assistant.api_key_set` only).
  import { api } from '../../lib/api.js';
  import { t } from '../../lib/i18n.svelte.js';
  import { MODEL_NAMES } from '../../lib/assistant.js';
  import TestButton from '../TestButton.svelte';

  let { stored = $bindable(), onsaved } = $props();

  const st = $derived(stored?.assistant || { enabled: false, api_key_set: false, model: 'claude-haiku-5-5', models: [] });
  let enabled = $state(false);
  let model = $state('claude-haiku-5-5');
  let key = $state('');
  let msg = $state('');
  let ok = $state(false);

  let filled = false;
  $effect(() => {
    if (filled || !stored?.assistant) return;
    filled = true;
    enabled = stored.assistant.enabled;
    model = stored.assistant.model;
  });

  async function save(extra = {}) {
    msg = '';
    try {
      stored = await api.saveSecrets({ assistant: { enabled, model, api_key: key.trim() || null, ...extra } });
      key = '';
      ok = true;
      msg = t('settings.saved');
      onsaved?.();
    } catch {
      ok = false;
      msg = t('app.api_error');
    }
  }

  const test = () => api.testIntegration({ integration: 'assistant', token: key.trim() || undefined, model });
</script>

<div class="box">
  <h3>✦ {t('assistant.settings_title')}</h3>
  <p class="hint">{t('assistant.settings_hint')}</p>
  <label class="check"><input type="checkbox" bind:checked={enabled} />{t('assistant.enable')}</label>
  <div class="grid2">
    <label class="field"><span>{t('assistant.model')}</span>
      <select class="input" bind:value={model}>
        {#each st.models.length ? st.models : Object.keys(MODEL_NAMES) as m (m)}
          <option value={m}>{MODEL_NAMES[m] || m} · {t(`assistant.model_${m.split('-')[1]}`)}</option>
        {/each}
      </select>
      <small>{t('assistant.model_hint')}</small></label>
    <label class="field"><span>{t('assistant.key')}</span>
      <input class="input" type="password" bind:value={key} autocomplete="off" spellcheck="false"
        placeholder={st.api_key_set ? t('integrations.keep') : 'sk-ant-…'} />
      <small>{t('assistant.key_hint')}</small></label>
  </div>
  <p class="hint privacy">{t('assistant.privacy_long')}</p>
  <div class="actions">
    <TestButton run={test} disabled={!key.trim() && !st.api_key_set} />
    {#if st.api_key_set}
      <button class="btn link" type="button" onclick={() => save({ api_key: '', enabled: false })}>{t('assistant.clear_key')}</button>
    {/if}
    <span class="spacer"></span>
    {#if msg}<span class={ok ? 'ok-msg' : 'problems'}>{msg}</span>{/if}
    <button class="btn" type="button" onclick={() => save()}>{t('assistant.save')}</button>
  </div>
</div>

<style>
  h3 { margin: 0 0 4px; }
  .privacy { font-size: 11.5px; }
  .actions { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
  .spacer { flex: 1; }
</style>
