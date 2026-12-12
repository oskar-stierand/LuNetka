<script>
  import { t } from '../lib/i18n.svelte.js';
  import { issueText } from '../lib/status.js';

  let { issues = [] } = $props();
</script>

<main class="card" role="alert">
  <h2>{t('errors.title')}</h2>
  <p class="intro">{t('errors.intro')}</p>
  <ul>
    {#each issues as issue, i (i)}
      <li>
        {issueText(issue)}
        {#if issue.path}<span class="where">{t('errors.where')}: <code>{issue.path}</code></span>{/if}
      </li>
    {/each}
  </ul>
</main>

<style>
  .card { max-width: 720px; margin: 48px auto; padding: 28px 32px; background: var(--panel); border: 1px solid rgba(248, 81, 73, 0.45); border-radius: 16px; }
  h2 { margin: 0 0 8px; font-size: 20px; color: var(--red); }
  .intro { color: var(--muted); margin: 0 0 18px; line-height: 1.5; }
  ul { margin: 0; padding-left: 20px; line-height: 1.6; }
  li { margin-bottom: 8px; }
  .where { display: block; color: var(--muted); font-size: 12px; }
  code { font-family: ui-monospace, Menlo, monospace; }
</style>
