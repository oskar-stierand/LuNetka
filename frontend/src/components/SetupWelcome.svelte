<script>
  import { t } from '../lib/i18n.svelte.js';

  const STEPS = ['welcome', 'password', 'sites', 'devices', 'tailscale', 'integrations', 'done'];
</script>

<main class="card">
  <h2>{t('setup.title')}</h2>
  <p class="intro">{t('setup.intro')}</p>
  <h3>{t('setup.wizard_title')}</h3>
  <ol>
    {#each STEPS as s (s)}<li>{t(`setup.steps.${s}`)}</li>{/each}
  </ol>
  <p class="note">{t('setup.coming')}</p>
</main>

<style>
  .card { max-width: 620px; margin: 48px auto; padding: 28px 32px; background: var(--panel); border: 1px solid var(--line); border-radius: 16px; }
  h2 { margin: 0 0 8px; font-size: 22px; }
  .intro { color: var(--muted); margin: 0 0 22px; line-height: 1.5; }
  h3 { font-size: 13px; text-transform: uppercase; letter-spacing: 0.06em; color: var(--muted); margin: 0 0 10px; }
  ol { margin: 0 0 22px; padding-left: 22px; line-height: 1.9; }
  .note { font-size: 13px; line-height: 1.5; padding: 12px 14px; border-radius: 10px; background: rgba(74, 168, 255, 0.08); border: 1px solid rgba(74, 168, 255, 0.25); margin: 0; }
</style>
