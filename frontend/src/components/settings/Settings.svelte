<script>
  import { onMount, tick } from 'svelte';
  import { api, ApiError } from '../../lib/api.js';
  import { LANGUAGES, t } from '../../lib/i18n.svelte.js';
  import { issueText } from '../../lib/status.js';
  import { uniqueId } from '../../lib/ids.js';
  import { applyFormSite, cleanNode, defaultParent, formSite, newMonitor, removeSite, siteOf } from '../../lib/editing.js';
  import { NODE_ICONS } from '../../lib/icons.js';
  import DeviceForm from './DeviceForm.svelte';
  import IntegrationsForm from '../IntegrationsForm.svelte';
  import AssistantForm from './AssistantForm.svelte';
  import MetricsForm from './MetricsForm.svelte';
  import Discover from './Discover.svelte';
  import AlertsForm from './AlertsForm.svelte';
  import { cleanAlerts, withDefaults } from '../../lib/alerts.js';
  import { applyMatch, matchKey, matchText, needsAction } from '../../lib/tailnet.js';

  // prefill: a check to put into the opened device's form (from the port scan; not saved until the user saves)
  let { intent = null, prefill = null, onprefilled, onsaved, onclose, onloggedout, ondemo = null } = $props();

  const TABS = ['devices', 'sites', 'links', 'general', 'integrations', 'alerts', 'security'];
  let tab = $state('devices');
  let draft = $state(null);
  let dirty = $state(false);
  let loadError = $state('');
  let problems = $state([]);
  let saved = $state(false);
  let busy = $state(false);

  // device editor
  let editing = $state(null); // form copy
  let editingId = $state(null); // null = new device

  let finding = $state(false);

  // backup / import
  let importCheck = $state(null); // {text, summary} | {issues}
  let importMsg = $state('');
  let fileInput = $state(null);

  // integrations
  let stored = $state(null);
  let secrets = $state({ home_assistant: { url: '', token: '' }, truenas: { url: '', api_key: '', verify_tls: false },
    snmp: { community: '' } });
  let secretsMsg = $state('');

  // password
  let pw = $state({ current: '', next: '', confirm: '' });
  let pwMsg = $state('');
  let pwOk = $state(false);

  onMount(async () => {
    try {
      const res = await api.adminConfig();
      if (res.state === 'error') {
        loadError = t('settings.config_error');
        return;
      }
      draft = res.config || { version: 2, title: '', language: 'en', refresh_seconds: 30, sites: [], nodes: [], links: [] };
      draft.links ||= [];
      draft.alerts = withDefaults(draft.alerts);
      openRequested();
      loadMatches();
      stored = await api.secrets();
      secrets.home_assistant.url = stored.home_assistant.url || '';
      secrets.truenas.url = stored.truenas.url || '';
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) onloggedout?.();
      else loadError = t('app.api_error');
    }
  });

  // opened from the map (see App.svelte `intent`): go straight to the right place
  let findSite = $state(null);

  async function openRequested() {
    if (!intent) return;
    const { kind, id } = intent;
    const site = draft.sites.find((x) => x.id === id);
    if (kind === 'device') {
      const n = draft.nodes.find((x) => x.id === id);
      if (!n) return;
      tab = 'devices';
      edit(n);
      if (prefill) {
        editing.monitor = { ...newMonitor(prefill.type), ...prefill };
        onprefilled?.();
      }
      await tick();
      document.querySelector('.box.form')?.scrollIntoView({ block: 'center' });
    } else if (kind === 'add' && site) {
      tab = 'devices';
      addDevice(site.id);
      await tick();
      document.querySelector('.box.form')?.scrollIntoView({ block: 'center' });
      document.querySelector('.box.form input')?.focus();
    } else if (kind === 'find' && site) {
      tab = 'devices';
      findSite = site.id;
      finding = true;
    } else if (kind === 'site' && site) {
      tab = 'sites';
      await tick();
      const el = document.querySelector(`[data-site="${CSS.escape(site.id)}"]`);
      el?.scrollIntoView({ block: 'center' });
      el?.focus();
      el?.select();
    } else if (kind === 'newsite') {
      tab = 'sites';
      addSite();
      await tick();
      const els = document.querySelectorAll('[data-site]');
      els[els.length - 1]?.focus();
      els[els.length - 1]?.select();
    }
  }

  // ------------------------------------------------------------ Tailscale layer suggestions
  const IGNORED_KEY = 'lunetka.ignoredTailscaleMatches';
  let matches = $state([]);
  let ignored = $state(new Set(JSON.parse(localStorage.getItem(IGNORED_KEY) || '[]')));
  const pending = $derived(draft ? matches.filter((m) => needsAction(m, draft.nodes, ignored)) : []);

  async function loadMatches() {
    try {
      const res = await api.tailscaleMatches();
      matches = res.matches || [];
    } catch {
      matches = [];
    }
  }

  function acceptMatch(m) {
    const r = applyMatch($state.snapshot(draft), m);
    draft.nodes = r.nodes;
    draft.links = r.links;
    changed();
  }

  function ignoreMatch(m) {
    ignored = new Set([...ignored, matchKey(m)]);
    localStorage.setItem(IGNORED_KEY, JSON.stringify([...ignored]));
  }

  const changed = () => { dirty = true; saved = false; };
  const nodeName = (id) => draft.nodes.find((n) => n.id === id)?.name || id;
  const nodesInSite = (siteId) => draft.nodes.filter((n) => siteOf(draft.nodes, n.id) === siteId);

  // ------------------------------------------------------------ devices
  function toForm(n) {
    const monitor = n.monitor ? { ...newMonitor(n.monitor.type), ...n.monitor } : null;
    if (monitor?.down_states) monitor.down_states = monitor.down_states.join(', ');
    return {
      ...structuredClone($state.snapshot(n)),
      parent: n.parent || '', site: n.site || '', address: n.address || '', meta: n.meta || '', tailscale: n.tailscale || '',
      link: { kind: n.link?.kind || 'cable', label: n.link?.label || '', port: n.link?.port || '', socket: n.link?.socket ?? '' },
      monitor, fieldRows: Object.entries(n.fields || {}), loc: formSite(draft.nodes, n),
      ports: { lan: n.ports?.lan ?? '', wan: n.ports?.wan ?? '' },
    };
  }

  function edit(n) {
    editingId = n.id;
    editing = toForm(n);
  }

  let newSiteId = $state(null); // location the new-device form was opened from

  function addDevice(siteId = draft.sites[0]?.id) {
    editingId = null;
    newSiteId = siteId;
    editing = toForm({ id: '', type: 'server', name: '', parent: defaultParent(draft.nodes, siteId), site: siteId,
      monitor: { type: 'ping' } });
    editing.loc = siteId;
  }

  function applyEdit() {
    const form = applyFormSite(draft.nodes, $state.snapshot(editing));
    if (!form.parent && !form.site) form.site = draft.sites[0]?.id;
    if (editingId === null) {
      form.id = uniqueId(form.name || form.type, new Set(draft.nodes.map((n) => n.id)), 'device');
      draft.nodes.push(cleanNode(form));
    } else {
      draft.nodes[draft.nodes.findIndex((n) => n.id === editingId)] = cleanNode(form);
    }
    editing = null;
    changed();
  }

  function deleteNode() {
    draft.nodes = draft.nodes.filter((n) => n.id !== editingId);
    draft.links = draft.links.filter((l) => l.a !== editingId && l.b !== editingId);
    editing = null;
    changed();
  }

  // ------------------------------------------------------------ sites / links
  function addSite() {
    const id = uniqueId(t('wizard.defaults.site'), new Set(draft.sites.map((s) => s.id)), 'site');
    draft.sites.push({ id, name: t('wizard.defaults.site') });
    changed();
  }

  // scan the network of a location (an empty one gets a proposed tree, see Discover)
  async function findIn(siteId) {
    tab = 'devices';
    finding = false;
    await tick();
    findSite = siteId;
    finding = true;
  }

  // deleting a location with everything in it: the user types its name to confirm
  let deleting = $state(null); // {id, typed}
  const deletion = $derived(deleting ? removeSite($state.snapshot(draft), deleting.id) : null);
  const siteCount = (id) => draft.nodes.filter((n) => siteOf(draft.nodes, n.id) === id).length;

  function confirmDelete() {
    const res = removeSite($state.snapshot(draft), deleting.id);
    draft.sites = res.config.sites;
    draft.nodes = res.config.nodes;
    draft.links = res.config.links;
    deleting = null;
    changed();
  }

  function addLink() {
    const [a, b] = draft.nodes;
    if (a && b) draft.links.push({ a: a.id, b: b.id, kind: 'tailscale', label: '' });
    changed();
  }

  // ------------------------------------------------------------ save
  async function save() {
    busy = true;
    problems = [];
    try {
      const payload = $state.snapshot(draft);
      payload.links = payload.links.map((l) => (l.label ? l : { a: l.a, b: l.b, kind: l.kind }));
      payload.alerts = cleanAlerts(payload.alerts, payload.nodes);
      await api.saveConfig(payload);
      dirty = false;
      saved = true;
      onsaved?.();
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) return onloggedout?.();
      problems = e instanceof ApiError && e.issues.length ? e.issues.map((i) => `${issueText(i)} (${i.path})`) : [t('app.api_error')];
    } finally {
      busy = false;
    }
  }

  // ------------------------------------------------------------ backup
  async function loadDraft() {
    const res = await api.adminConfig();
    draft = res.config;
    draft.links ||= [];
    draft.alerts = withDefaults(draft.alerts);
    dirty = false;
  }

  async function pickFile(e) {
    const file = e.currentTarget.files?.[0];
    e.currentTarget.value = '';
    importMsg = '';
    importCheck = null;
    if (!file) return;
    const text = await file.text();
    try {
      const res = await api.importConfig(text, false);
      importCheck = { text, summary: res.summary, name: file.name };
    } catch (err) {
      importCheck = { issues: err instanceof ApiError && err.issues.length ? err.issues.map(issueText) : [t('app.api_error')] };
    }
  }

  async function applyImport() {
    if (dirty) return (importMsg = t('backup.unsaved_first'));
    if (!confirm(t('backup.confirm'))) return;
    try {
      await api.importConfig(importCheck.text, true);
      importCheck = null;
      await loadDraft();
      importMsg = t('backup.applied');
      onsaved?.();
    } catch (err) {
      importCheck = { issues: err instanceof ApiError && err.issues.length ? err.issues.map(issueText) : [t('app.api_error')] };
    }
  }

  async function saveSecrets() {
    secretsMsg = '';
    const s = $state.snapshot(secrets);
    try {
      stored = await api.saveSecrets({
        home_assistant: { url: s.home_assistant.url, token: s.home_assistant.token || null },
        truenas: { url: s.truenas.url, api_key: s.truenas.api_key || null },
        snmp: { community: s.snmp.community || null },
      });
      secrets.home_assistant.token = '';
      secrets.truenas.api_key = '';
      secrets.snmp.community = '';
      secretsMsg = t('settings.saved');
    } catch {
      secretsMsg = t('app.api_error');
    }
  }

  async function clearSecret(kind) {
    stored = await api.saveSecrets(kind === 'ha' ? { home_assistant: { token: '' } }
      : kind === 'snmp' ? { snmp: { community: '' } } : { truenas: { api_key: '' } });
  }

  async function changePassword() {
    pwMsg = '';
    pwOk = false;
    if (pw.next.length < 8) return (pwMsg = t('wizard.password.too_short', { min: 8 }));
    if (pw.next !== pw.confirm) return (pwMsg = t('wizard.password.mismatch'));
    try {
      await api.changePassword(pw.current, pw.next);
      pw = { current: '', next: '', confirm: '' };
      pwOk = true;
      pwMsg = t('settings.password_changed');
    } catch (e) {
      pwMsg = e instanceof ApiError && e.status === 401 ? t('login.wrong') : t('app.api_error');
    }
  }

  async function logout() {
    await api.logout();
    onloggedout?.();
  }

  function close() {
    if (dirty && !confirm(t('settings.discard'))) return;
    onclose?.();
  }
</script>

<main class="panel wide">
  <div class="head">
    <h2>{t('settings.title')}</h2>
    <span class="spacer"></span>
    {#if dirty}<span class="badge">{t('settings.unsaved')}</span>{:else if saved}<span class="ok-msg">✓ {t('settings.saved')}</span>{/if}
    <button class="btn" type="button" onclick={save} disabled={!dirty || busy || !draft}>{t('common.save')}</button>
    <button class="btn secondary" type="button" onclick={close}>{t('settings.to_map')}</button>
  </div>

  {#if problems.length}
    <ul class="problems" role="alert">{#each problems as p, i (i)}<li>{p}</li>{/each}</ul>
  {/if}

  {#if loadError}
    <p class="problems">{loadError}</p>
  {:else if !draft}
    <p class="hint">{t('app.loading')}</p>
  {:else}
    <nav class="tabs" aria-label={t('settings.title')}>
      {#each TABS as x (x)}
        <button type="button" class="tab" class:on={tab === x} onclick={() => (tab = x)}>{t(`settings.tabs.${x}`)}</button>
      {/each}
    </nav>

    {#if tab === 'devices'}
      {#if pending.length}
        <div class="box ts-sugg">
          <b>{t('tsmatch.title')}</b>
          <p class="hint">{t('tsmatch.hint')}</p>
          {#each pending as m (matchKey(m))}
            <div class="item">
              <span class="nm">
                <b>{nodeName(m.node)}</b>
                <small>{m.duplicate ? t('tsmatch.duplicate', { peer: m.peer.name, dup: nodeName(m.duplicate) })
                  : t(matchText(m.match), { peer: m.peer.name, ip: m.peer.ip })}</small>
              </span>
              <button class="btn link small" type="button" onclick={() => ignoreMatch(m)}>{t('tsmatch.ignore')}</button>
              <button class="btn small" type="button" onclick={() => acceptMatch(m)}>
                {m.duplicate ? t('tsmatch.merge') : t('tsmatch.link')}</button>
            </div>
          {/each}
        </div>
      {/if}
      {#if !(editing && editingId === null)}
        <div class="row-btns">
          <button class="btn secondary small" type="button" onclick={() => addDevice()} disabled={!!editing || !draft.sites.length}>+ {t('wizard.site.add_device')}</button>
          <button class="btn secondary small" type="button" onclick={() => (finding = !finding)} disabled={!!editing}>
            {finding ? t('discover.hide') : `🔍 ${t('discover.find_short')}`}</button>
        </div>
        {#if finding}<Discover bind:draft site={findSite} onchange={changed} />{/if}
      {/if}
      {#each draft.sites as s (s.id)}
        <div class="site-head">
          <h3>{s.name}</h3>
          <button class="btn link small" type="button" onclick={() => addDevice(s.id)} disabled={!!editing}>+ {t('settings.add_here')}</button>
        </div>
        {#if editing && editingId === null && newSiteId === s.id}
          <h4 class="new">{t('settings.new_device')}</h4>
          <DeviceForm bind:node={editing} nodes={draft.nodes} sites={draft.sites} onapply={applyEdit} oncancel={() => (editing = null)} />
        {/if}
        {#if !nodesInSite(s.id).length && !(editing && editingId === null && newSiteId === s.id)}
          <p class="hint">{t('settings.site_empty')}</p>
        {/if}
        {#each nodesInSite(s.id) as n (n.id)}
          {#if editing && editingId === n.id}
            <DeviceForm bind:node={editing} nodes={draft.nodes} sites={draft.sites}
              onapply={applyEdit} oncancel={() => (editing = null)} ondelete={deleteNode} />
          {:else}
            <div class="item">
              <span class="ic">{@html NODE_ICONS[n.type] || NODE_ICONS.other}</span>
              <span class="nm"><b>{n.name}</b>
                <small>{n.parent ? t('settings.via', { parent: nodeName(n.parent) }) : t('settings.root')}{n.address ? ` · ${n.address}` : ''}</small></span>
              <span class="tag">{t(`monitor.${n.monitor?.type || 'none'}`)}</span>
              <button class="btn secondary small" type="button" onclick={() => edit(n)} disabled={!!editing}>{t('common.edit')}</button>
            </div>
          {/if}
        {/each}
      {/each}

    {:else if tab === 'sites'}
      <p class="hint">{t('settings.sites_hint')}</p>
      {#each draft.sites as s, i (s.id)}
        <div class="item">
          <input class="input" bind:value={s.name} oninput={changed} aria-label={t('wizard.sites.name')} data-site={s.id} />
          <select class="input pos" value={s.position || 'top'} onchange={(e) => { s.position = e.currentTarget.value; changed(); }} aria-label={t('settings.position')}>
            <option value="top">{t('settings.position_top')}</option>
            <option value="bottom">{t('settings.position_bottom')}</option>
          </select>
          {#if !draft.nodes.some((n) => siteOf(draft.nodes, n.id) === s.id)}
            <button class="btn secondary small" type="button" onclick={() => findIn(s.id)}>🔍 {t('discover.find_short')}</button>
          {/if}
          {#if siteCount(s.id)}
            <button class="btn link del" type="button" onclick={() => (deleting = { id: s.id, typed: '' })}
              disabled={deleting?.id === s.id}>{t('settings.site_delete', { count: siteCount(s.id) })}</button>
          {:else}
            <button class="btn link" type="button" onclick={() => { draft.sites.splice(i, 1); changed(); }}>{t('common.remove')}</button>
          {/if}
        </div>
        {#if deleting?.id === s.id && deletion}
          <div class="box confirm" role="alertdialog" aria-labelledby="del-{s.id}">
            <p id="del-{s.id}"><b>{t('settings.site_delete_title', { site: s.name })}</b></p>
            <p>{t('settings.site_delete_what', { count: deletion.nodes, links: deletion.links })}</p>
            <label class="field"><span>{t('settings.site_delete_type', { site: s.name })}</span>
              <input class="input" bind:value={deleting.typed} autocomplete="off" spellcheck="false"
                onkeydown={(e) => e.key === 'Enter' && deleting.typed.trim() === s.name.trim() && confirmDelete()} /></label>
            <div class="row">
              <button class="btn secondary small" type="button" onclick={() => (deleting = null)}>{t('common.cancel')}</button>
              <button class="btn small danger" type="button" disabled={deleting.typed.trim() !== s.name.trim()}
                onclick={confirmDelete}>{t('settings.site_delete_confirm', { count: deletion.nodes })}</button>
            </div>
          </div>
        {/if}
      {/each}
      <button class="btn secondary small" type="button" onclick={addSite}>+ {t('wizard.sites.add')}</button>

    {:else if tab === 'links'}
      <p class="hint">{t('settings.links_hint')}</p>
      {#each draft.links as l, i (i)}
        <div class="item">
          <select class="input" bind:value={l.a} onchange={changed}>{#each draft.nodes as n (n.id)}<option value={n.id}>{n.name}</option>{/each}</select>
          <span>↔</span>
          <select class="input" bind:value={l.b} onchange={changed}>{#each draft.nodes as n (n.id)}<option value={n.id}>{n.name}</option>{/each}</select>
          <select class="input" bind:value={l.kind} onchange={changed}>
            {#each ['cable', 'wifi', 'internet', 'tailscale'] as k (k)}<option value={k}>{t(`link.${k}`)}</option>{/each}
          </select>
          <input class="input" bind:value={l.label} oninput={changed} placeholder={t('settings.link_label')} />
          <button class="btn link" type="button" onclick={() => { draft.links.splice(i, 1); changed(); }}>×</button>
        </div>
      {/each}
      <button class="btn secondary small" type="button" onclick={addLink} disabled={draft.nodes.length < 2}>+ {t('settings.add_link')}</button>

    {:else if tab === 'general'}
      <label class="field"><span>{t('wizard.welcome.name')}</span><input class="input" bind:value={draft.title} oninput={changed} /></label>
      <div class="grid2">
        <label class="field"><span>{t('settings.default_language')}</span>
          <select class="input" bind:value={draft.language} onchange={changed}>
            {#each LANGUAGES as l (l.code)}<option value={l.code}>{l.name}</option>{/each}
          </select>
          <small>{t('settings.default_language_hint')}</small></label>
        <label class="field"><span>{t('settings.refresh')}</span>
          <input class="input" type="number" min="5" max="3600" bind:value={draft.refresh_seconds} oninput={changed} /></label>
      </div>

      <h3>{t('backup.title')}</h3>
      <p class="hint">{t('backup.hint')}</p>
      <div class="row-btns">
        <a class="btn secondary small" href={api.exportUrl} download="lunetka-config.yaml">⬇ {t('backup.export')}</a>
        <button class="btn secondary small" type="button" onclick={() => fileInput.click()}>⬆ {t('backup.import')}</button>
        <input type="file" accept=".yaml,.yml,text/yaml,application/x-yaml" hidden bind:this={fileInput} onchange={pickFile} />
      </div>
      {#if importCheck?.issues}
        <ul class="problems" role="alert">{#each importCheck.issues as p, i (i)}<li>{p}</li>{/each}</ul>
      {:else if importCheck?.summary}
        <div class="box">
          <p><b>{importCheck.name}</b><br />{t('backup.summary', importCheck.summary)}</p>
          {#if importCheck.summary.migrated}<p class="hint">{t('backup.migrated')}</p>{/if}
          <div class="actions">
            <button class="btn link" type="button" onclick={() => (importCheck = null)}>{t('common.cancel')}</button>
            <span class="spacer"></span>
            <button class="btn" type="button" onclick={applyImport}>{t('backup.apply')}</button>
          </div>
        </div>
      {/if}
      {#if importMsg}<p class={importMsg === t('backup.applied') ? 'ok-msg' : 'problems'}>{importMsg}</p>{/if}

      <MetricsForm bind:stored />

      {#if ondemo}
        <h3>{t('demo.title')}</h3>
        <p class="hint">{t('demo.settings_hint')}</p>
        <button class="btn secondary small" type="button"
          onclick={() => { if (!dirty || confirm(t('settings.discard'))) ondemo(); }}>{t('demo.view')}</button>
      {/if}

    {:else if tab === 'integrations'}
      <p class="hint">{t('settings.integrations_hint')}</p>
      <IntegrationsForm bind:secrets {stored} />
      <div class="actions">
        <span>
          {#if stored?.home_assistant.token_set}<button class="btn link" type="button" onclick={() => clearSecret('ha')}>{t('settings.clear_ha')}</button>{/if}
          {#if stored?.truenas.api_key_set}<button class="btn link" type="button" onclick={() => clearSecret('tn')}>{t('settings.clear_tn')}</button>{/if}
          {#if stored?.snmp?.community_set}<button class="btn link" type="button" onclick={() => clearSecret('snmp')}>{t('settings.clear_snmp')}</button>{/if}
        </span>
        <span class="spacer"></span>
        {#if secretsMsg}<span class="ok-msg">{secretsMsg}</span>{/if}
        <button class="btn" type="button" onclick={saveSecrets}>{t('settings.save_integrations')}</button>
      </div>
      <AssistantForm bind:stored {onsaved} />

    {:else if tab === 'alerts'}
      <AlertsForm bind:draft bind:stored onchange={changed} />

    {:else if tab === 'security'}
      <h3>{t('settings.change_password')}</h3>
      <div class="narrow">
        <label class="field"><span>{t('settings.current_password')}</span>
          <input class="input" type="password" bind:value={pw.current} autocomplete="current-password" /></label>
        <label class="field"><span>{t('settings.new_password')}</span>
          <input class="input" type="password" bind:value={pw.next} autocomplete="new-password" /></label>
        <label class="field"><span>{t('wizard.password.confirm')}</span>
          <input class="input" type="password" bind:value={pw.confirm} autocomplete="new-password" /></label>
        {#if pwMsg}<p class={pwOk ? 'ok-msg' : 'problems'}>{pwMsg}</p>{/if}
        <button class="btn" type="button" onclick={changePassword} disabled={!pw.current || !pw.next}>{t('settings.change_password')}</button>
      </div>
      <h3>{t('settings.session')}</h3>
      <button class="btn secondary" type="button" onclick={logout}>{t('settings.logout')}</button>
    {/if}
  {/if}
</main>

<style>
  .wide { max-width: 900px; }
  .head { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; margin-bottom: 8px; }
  .head h2 { margin: 0; }
  .spacer { flex: 1; }
  .badge { font-size: 12px; color: var(--amber); }
  .tabs { display: flex; gap: 4px; border-bottom: 1px solid var(--line); margin: 14px 0 18px; flex-wrap: wrap; }
  .tab { background: none; border: 0; border-bottom: 2px solid transparent; color: var(--muted); padding: 8px 12px; cursor: pointer; font: inherit; }
  .tab.on { color: var(--text); border-bottom-color: var(--accent); }
  .item { display: flex; align-items: center; gap: 10px; padding: 8px 0; border-bottom: 1px solid var(--line); }
  .item .input { flex: 1; min-width: 0; }
  .item .pos { flex: 0 0 170px; }
  .del { color: var(--red); }
  .confirm { border-color: rgba(248, 81, 73, 0.45); margin: 8px 0 12px; }
  .confirm p { margin: 0 0 8px; }
  .confirm .row { display: flex; justify-content: flex-end; gap: 8px; }
  .confirm .danger:disabled { opacity: .45; cursor: not-allowed; }
  .ic { width: 18px; height: 18px; color: var(--muted); flex: none; }
  .ic :global(svg) { width: 100%; height: 100%; display: block; }
  .nm { flex: 1; display: flex; flex-direction: column; font-size: 13px; }
  .nm small { color: var(--muted); font-size: 11.5px; }
  .tag { font-size: 11px; border: 1px solid var(--line); border-radius: 10px; padding: 2px 8px; color: var(--muted); }
  .narrow { max-width: 380px; }
  .site-head { display: flex; align-items: baseline; gap: 12px; }
  .site-head h3 { margin-bottom: 6px; }
  h4.new { font-size: 13px; margin: 4px 0 6px; color: var(--accent); }
  .ts-sugg { border-color: var(--ts); }
  .ts-sugg .item:last-child { border-bottom: 0; }
  .row-btns { display: flex; gap: 8px; flex-wrap: wrap; margin-bottom: 12px; }
  a.btn { text-decoration: none; display: inline-flex; align-items: center; }
</style>
