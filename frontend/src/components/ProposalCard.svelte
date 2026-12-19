<script>
  // A config change proposal of the AI assistant (backend/proposals.py), shown in the
  // chat. It is inert: "Open in Settings" loads it there as unsaved changes and the
  // user saves it with the usual Save; "Discard" only marks it. The state is asked
  // from the server whenever the card is shown (saved elsewhere → outdated).
  import { api } from '../lib/api.js';
  import { t } from '../lib/i18n.svelte.js';
  import { cardState, changeLine, savedProposals } from '../lib/proposals.js';
  import { findingKey, findingParams } from '../lib/review.js';

  /** proposal: {id, changes, warnings, names}; conversation: the chat's id;
   *  onopen(id): open it in Settings (null in the demo: there is no Settings) */
  let { proposal, conversation, onopen = null } = $props();

  let state = $state('loading');
  let busy = $state(false);
  const names = $derived(proposal.names || {});
  const nameOf = (id) => names[id] || id;
  const lines = $derived((proposal.changes || []).map((c) => changeLine(c, { t, names })));

  async function refresh() {
    const here = savedProposals(sessionStorage).has(proposal.id);
    try {
      state = cardState((await api.proposal(proposal.id, conversation)).state, here);
    } catch {
      state = cardState(null, here);
    }
  }
  $effect(() => {
    void proposal.id;
    refresh();
  });

  async function discard() {
    busy = true;
    try {
      await api.discardProposal(proposal.id, conversation);
      state = 'discarded';
    } catch {
      await refresh();
    } finally {
      busy = false;
    }
  }
</script>

<div class="card" class:inactive={state !== 'open' && state !== 'loading'}>
  <div class="head">
    <b>{t('proposal.title')}</b>
    {#if state !== 'loading' && state !== 'open'}<span class="state {state}">{t(`proposal.state.${state}`)}</span>{/if}
  </div>
  <ul class="changes">
    {#each lines as l, i (i)}
      <li><span class="sign s{l.sign === '+' ? 'add' : l.sign === '−' ? 'rm' : 'mod'}" aria-hidden="true">{l.sign}</span>{l.text}</li>
    {/each}
  </ul>
  {#if proposal.warnings?.length}
    <ul class="warn">
      {#each proposal.warnings as w, i (i)}
        <li>⚠ {t(findingKey(w), findingParams(w, { nameOf, t }))}</li>
      {/each}
    </ul>
  {/if}
  {#if state === 'open'}
    <p class="hint">{t('proposal.not_saved')}</p>
    <div class="acts">
      <button class="btn link small" type="button" onclick={discard} disabled={busy}>{t('proposal.discard')}</button>
      {#if onopen}
        <button class="btn small" type="button" onclick={() => onopen(proposal.id)} disabled={busy}>{t('proposal.open')}</button>
      {:else}
        <span class="hint">{t('proposal.demo')}</span>
      {/if}
    </div>
  {:else if state !== 'loading'}
    <p class="hint">{t(`proposal.state_hint.${state}`)}</p>
  {/if}
</div>

<style>
  .card { border: 1px solid rgba(74, 168, 255, 0.4); border-radius: 10px; padding: 10px 12px; margin-top: 8px; background: var(--bg); }
  .card.inactive { border-color: var(--line); }
  .head { display: flex; align-items: center; gap: 8px; font-size: 12.5px; margin-bottom: 6px; }
  .state { font-size: 11px; border: 1px solid var(--line); border-radius: 10px; padding: 1px 7px; color: var(--muted); }
  .state.saved { color: var(--green); border-color: rgba(63, 185, 80, 0.5); }
  .state.outdated, .state.expired { color: var(--amber); }
  ul { list-style: none; margin: 0; padding: 0; font-size: 12.5px; line-height: 1.45; }
  .changes li { display: flex; gap: 6px; padding: 2px 0; overflow-wrap: anywhere; }
  .sign { font-family: ui-monospace, Menlo, monospace; font-weight: 700; width: 12px; flex: none; text-align: center; }
  .sadd { color: var(--green); }
  .smod { color: var(--amber); }
  .srm { color: var(--red); }
  .inactive .changes { opacity: 0.7; }
  .warn { margin-top: 6px; color: var(--amber); font-size: 12px; }
  .hint { color: var(--muted); font-size: 11.5px; margin: 6px 0 0; }
  .acts { display: flex; justify-content: flex-end; align-items: center; gap: 8px; margin-top: 8px; flex-wrap: wrap; }
  .acts .hint { margin: 0; }
</style>
