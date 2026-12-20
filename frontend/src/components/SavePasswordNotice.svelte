<script>
  // Shown wherever a new admin password is set: keep it somewhere safe.
  import { t } from '../lib/i18n.svelte.js';
</script>

<div class="notice" role="note">
  <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
    <rect x="4" y="10" width="16" height="11" rx="2" /><path d="M8 10V7a4 4 0 0 1 8 0v3" /><circle cx="12" cy="15.5" r="1.4" />
  </svg>
  <div>
    <strong>{t('login.save_title')}</strong>
    <p>{t('login.save_text')}</p>
  </div>
</div>

<style>
  .notice {
    display: flex; gap: 12px; align-items: flex-start; margin: 4px 0 16px; padding: 12px 14px;
    border: 1px solid rgba(210, 153, 34, 0.45); background: rgba(210, 153, 34, 0.1); border-radius: 10px;
  }
  .notice svg { color: var(--amber); flex: none; margin-top: 1px; }
  .notice strong { font-size: 13.5px; }
  .notice p { margin: 4px 0 0; color: var(--muted); font-size: 12.5px; line-height: 1.5; }
</style>
