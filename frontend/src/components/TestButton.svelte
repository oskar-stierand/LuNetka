<script>
  import { api, ApiError } from '../lib/api.js';
  import { t } from '../lib/i18n.svelte.js';
  import { issueText } from '../lib/status.js';
  import CheckResult from './CheckResult.svelte';

  /** run: async () => status object. Default: check `node` via /api/admin/check. */
  let { node = null, run = null, disabled = false, label = null } = $props();

  let busy = $state(false);
  let result = $state(null);
  let error = $state('');

  // a result belongs to the values it was run with: clear it when they change
  $effect(() => {
    JSON.stringify(node);
    result = null;
    error = '';
  });

  async function go() {
    busy = true;
    result = null;
    error = '';
    try {
      result = run ? await run() : await api.check($state.snapshot(node));
    } catch (e) {
      error = e instanceof ApiError && e.issues.length ? issueText(e.issues[0]) : t('app.api_error');
    } finally {
      busy = false;
    }
  }
</script>

<span class="test">
  <button class="btn secondary small" type="button" onclick={go} disabled={disabled || busy}>{label || t('common.test')}</button>
  <CheckResult {result} {busy} busyText={t('common.testing')} />
  {#if error}<span class="err">{error}</span>{/if}
</span>

<style>
  .test { display: inline-flex; align-items: center; gap: 10px; flex-wrap: wrap; }
  .err { color: var(--red); font-size: 12.5px; }
</style>
