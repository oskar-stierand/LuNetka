<script>
  // The "Prometheus metrics" box in Settings → General. On/off and the optional
  // bearer token live in secrets.yaml, saved with this box's own button; the token
  // is never sent back to the browser (`stored.metrics.token_set` only), so a
  // generated one is shown once, until this page is left.
  import { api } from '../../lib/api.js';
  import { t } from '../../lib/i18n.svelte.js';
  import { metricsUrl, newToken, scrapeTarget } from '../../lib/metrics.js';

  let { stored = $bindable() } = $props();

  const st = $derived(stored?.metrics || { enabled: false, token_set: false });
  const url = metricsUrl(location.href);
  const target = scrapeTarget(url);
  let enabled = $state(false);
  let token = $state('');
  let shown = $state('');   // the token just saved, to copy into Prometheus
  let msg = $state('');
  let ok = $state(false);

  let filled = false;
  $effect(() => {
    if (filled || !stored?.metrics) return;
    filled = true;
    enabled = stored.metrics.enabled;
  });

  const sample = $derived([
    'scrape_configs:',
    '  - job_name: lunetka',
    `    scheme: ${target.scheme}`,
    `    metrics_path: ${target.path}`,
    ...(st.token_set || token.trim()
      ? ['    authorization:', '      type: Bearer', '      credentials_file: /etc/prometheus/lunetka.token']
      : []),
    '    static_configs:',
    `      - targets: ['${target.target}']`,
  ].join('\n'));

  async function save(extra = {}) {
    msg = '';
    const typed = token.trim();
    try {
      stored = await api.saveSecrets({ metrics: { enabled, token: typed || null, ...extra } });
      shown = extra.token === '' ? '' : typed || shown;
      token = '';
      ok = true;
      msg = t('settings.saved');
    } catch {
      ok = false;
      msg = t('app.api_error');
    }
  }
</script>

<div class="box">
  <h3>{t('metrics.title')}</h3>
  <p class="hint">{t('metrics.hint')}</p>
  <label class="check"><input type="checkbox" bind:checked={enabled} />{t('metrics.enable')}</label>
  <p class="hint">{t('metrics.url')} <code>{url}</code></p>
  <div class="field"><span>{t('metrics.token')}</span>
    <div class="row">
      <input class="input mono" bind:value={token} aria-label={t('metrics.token')} autocomplete="off" spellcheck="false"
        placeholder={st.token_set ? t('integrations.keep') : t('metrics.token_none')} />
      <button class="btn secondary small" type="button" onclick={() => (token = newToken())}>{t('metrics.generate')}</button>
    </div>
    <small>{t('metrics.token_hint')}</small></div>
  {#if shown && st.token_set}
    <p class="hint">{t('metrics.copy_now')} <code class="mono">{shown}</code></p>
  {/if}
  <details>
    <summary class="hint">{t('metrics.sample')}</summary>
    <pre>{sample}</pre>
  </details>
  <div class="actions">
    {#if st.token_set}
      <button class="btn link" type="button" onclick={() => save({ token: '' })}>{t('metrics.clear_token')}</button>
    {/if}
    <span class="spacer"></span>
    {#if msg}<span class={ok ? 'ok-msg' : 'problems'}>{msg}</span>{/if}
    <button class="btn" type="button" onclick={() => save()}>{t('metrics.save')}</button>
  </div>
</div>

<style>
  h3 { margin: 0 0 4px; }
  .row { display: flex; gap: 8px; align-items: center; }
  .row .input { flex: 1; }
  .mono { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; }
  code { word-break: break-all; }
  pre { background: rgba(0, 0, 0, 0.25); border: 1px solid var(--line); border-radius: 8px; padding: 10px; font-size: 12px; overflow-x: auto; }
  summary { cursor: pointer; margin: 6px 0; }
  .actions { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
  .spacer { flex: 1; }
</style>
