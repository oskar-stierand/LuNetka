<script>
  import { LINK_LOOKS, linkLook, lookFields } from '../../lib/links.js';
  import { stateOf } from '../../lib/absence.js';
  import { onDestroy, onMount, tick, untrack } from 'svelte';
  import { SvelteSet } from 'svelte/reactivity';
  import { api, ApiError } from '../../lib/api.js';
  import { LANGUAGES, locale, t } from '../../lib/i18n.svelte.js';
  import { newPasswordProblems } from '../../lib/access.js';
  import PasswordInput from '../PasswordInput.svelte';
  import SavePasswordNotice from '../SavePasswordNotice.svelte';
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
  import { cleanAlerts, secretsPayload, SHOWN_FIELDS, withDefaults } from '../../lib/alerts.js';
  import { describeChanges, fingerprint, issueTarget } from '../../lib/unsaved.js';
  import { applyMatch, matchKey, matchText, needsAction } from '../../lib/tailnet.js';
  import { matchNode, siteReach, siteSummary, siteTree } from '../../lib/sites.js';
  import SiteCard from './SiteCard.svelte';
  import { affectedSites, changeLine, changedNodes, draftFromProposal, markProposalSaved, storedConversation }
    from '../../lib/proposals.js';

  // prefill: a check to put into the opened device's form (from the port scan; not saved until the user saves)
  let { intent = null, prefill = null, onprefilled, onsaved, onclose, onloggedout, ondemo = null } = $props();

  // Locations are managed on their cards in the Devices tab (name, map position, delete):
  // a location is mostly its devices, so one place for both.
  // Tabs by what the user came to do: the map's devices (with the extra links folded at
  // the bottom), who gets told about an outage, everything LuNetka connects to (Home
  // Assistant, TrueNAS, UniFi, SNMP, the AI assistant, Prometheus), the rest, and access.
  const TABS = ['devices', 'alerts', 'integrations', 'assistant', 'general', 'security'];
  let linksOpen = $state(false); // the "Extra links" section of the Devices tab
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
  let loadedJson = ''; // the saved config this draft started from (see save)
  let loadedConfig = $state.raw(null); // the same as an object: what the draft is compared with
  function setLoaded(config) {
    loadedJson = JSON.stringify(config);
    loadedConfig = config ? JSON.parse(loadedJson) : null;
  }

  // backup / import
  let importCheck = $state(null); // {text, summary} | {issues}
  let importMsg = $state('');
  let fileInput = $state(null);

  // integrations
  let stored = $state(null);
  let secrets = $state({ home_assistant: { url: '', token: '' }, truenas: { url: '', api_key: '', verify_tls: false },
    pangolin: { url: '', org: '', api_key: '', verify_tls: true },
    snmp: { community: '' }, unifi: { url: '', site: '', api_key: '', username: '', password: '', verify_tls: false } });
  // Everything that goes to secrets.yaml is typed into forms on three tabs; the values
  // live here, so a typed token survives a change of tab, and the one Save sends them
  // together with the config.
  let channels = $state({ ntfy: { url: '', token: '' }, telegram: { bot_token: '', chat_id: '' }, webhook: { url: '' } });
  let ai = $state({ enabled: false, model: 'claude-haiku-5-5', key: '' });
  let mx = $state({ enabled: false, token: '' });
  const UPDATE_HOW = ['docker', 'truenas', 'homeassistant', 'unraid']; // installs with their own instructions
  let update = $state(null); // {supported, enabled, current, latest, newer, checked_at} of the version check
  let mxShown = $state(''); // the metrics token just saved, shown once to copy
  let secretBase = $state(''); // the forms as they were filled from the saved values
  function secretState() {
    const s = $state.snapshot({ secrets, channels, ai, mx });
    delete s.secrets.truenas.verify_tls; // only for the Test button
    return JSON.stringify(s);
  }
  const secretsDirty = $derived(!!secretBase && secretState() !== secretBase);
  function fillSecrets() {
    const s = stored || {};
    secrets = { home_assistant: { url: s.home_assistant?.url || '', token: '' },
      truenas: { url: s.truenas?.url || '', api_key: '', verify_tls: secrets.truenas.verify_tls },
      pangolin: { url: s.pangolin?.url || '', org: s.pangolin?.org || '', api_key: '', verify_tls: s.pangolin?.verify_tls !== false },
      snmp: { community: '' },
      unifi: { url: s.unifi?.url || '', site: s.unifi?.site || '', api_key: '', username: s.unifi?.username || '', password: '',
        verify_tls: !!s.unifi?.verify_tls } };
    channels = { ntfy: { url: s.alerts?.ntfy?.url || '', token: '' }, telegram: { bot_token: '', chat_id: s.alerts?.telegram?.chat_id || '' },
      webhook: { url: '' } };
    ai = { enabled: !!s.assistant?.enabled, model: s.assistant?.model || 'claude-haiku-5-5', key: '' };
    mx = { enabled: !!s.metrics?.enabled, token: '' };
    secretBase = secretState();
  }

  // password
  let pw = $state({ current: '', next: '', confirm: '' });
  let pwMsg = $state('');
  let pwOk = $state(false);
  // this browser's session (Settings → Access)
  let sessionExpires = $state(null);
  // opened from Home Assistant's sidebar (Ingress): HA owns the session, and the
  // password (for the network address only) is set without the current one
  let viaHa = $state(false);
  let hasPassword = $state(true);
  let othersMsg = $state('');
  let othersOk = $state(false);
  $effect(() => {
    if (tab === 'security') untrack(loadSession);
  });
  async function loadSession() {
    try {
      const a = await api.auth();
      sessionExpires = a.session_expires || null;
      viaHa = !!a.ingress;
      hasPassword = !!a.password_set;
    } catch {
      sessionExpires = null;
    }
  }
  const expiresText = $derived(sessionExpires
    ? new Intl.DateTimeFormat(locale(), { dateStyle: 'long', timeStyle: 'short' }).format(new Date(sessionExpires * 1000))
    : '');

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
      if (draft.sites.length === 1) openCards.add(draft.sites[0].id);
      setLoaded(res.config);
      if (intent?.kind === 'proposal') await loadProposal(intent.id, res);
      openRequested();
      loadStatus();
      loadMatches();
      stored = await api.secrets();
      fillSecrets();
      api.updateState().then((u) => { update = u; }).catch(() => {});
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) onloggedout?.();
      else loadError = t('app.api_error');
    }
  });

  // ------------------------------------------------------------ AI change proposal
  // The assistant's "Open in Settings" (#/settings/proposal/<id>): its proposed config
  // becomes this draft as unsaved changes; the user reviews it and presses Save, which
  // runs the usual conflict check against the config the proposal started from.
  // There is never a second draft to merge with: the draft lives only while Settings
  // is open, and the assistant panel is on the map, so opening a proposal always
  // starts from the saved config. A proposal that is no longer open (saved elsewhere
  // meanwhile, discarded, expired) is not loaded; a note says why.
  let proposal = $state(null); // {id, changes, names, warnings} while the draft is a proposal
  let proposalNote = $state(''); // why a proposal was not loaded
  const proposalChanged = $derived(proposal ? changedNodes(proposal.changes) : new Set());

  async function loadProposal(id, current) {
    let view = null;
    try {
      view = await api.proposal(id, storedConversation(sessionStorage));
    } catch { /* expired, or another tab's chat */ }
    const r = draftFromProposal(view, current);
    if (r.state) {
      proposalNote = t(`proposal.state_hint.${r.state}`);
      return;
    }
    draft = r.draft;
    setLoaded(JSON.parse(r.loadedJson));
    proposal = { id, changes: view.changes, names: view.names, warnings: view.warnings };
    for (const s of affectedSites(view.changes, view.config)) openCards.add(s);
    changed();
  }

  async function discardProposal() {
    if (!proposal) return;
    api.discardProposal(proposal.id, storedConversation(sessionStorage)).catch(() => {});
    proposal = null;
    await loadDraft();
  }

  // opened from the map (see App.svelte `intent`): go straight to the right place
  let findSite = $state(null);
  let findServer = $state(null); // the DHCP server whose network is searched
  let findStart = $state(null); // the search's first tab ('clients' from the change log)
  let scanJobs = $state({}); // location id ('' = the general search) → its LAN search, so hiding it keeps the results

  async function openRequested() {
    if (!intent) return;
    const { kind, id } = intent;
    const site = draft.sites.find((x) => x.id === id);
    if (kind === 'device') {
      const n = draft.nodes.find((x) => x.id === id);
      if (!n) return;
      tab = 'devices';
      openCards.add(siteOf(draft.nodes, n.id));
      edit(n);
      if (prefill) {
        editing.monitor = { ...newMonitor(prefill.type), ...prefill };
        onprefilled?.();
      }
      await tick();
      document.querySelector('.box.form')?.scrollIntoView({ block: 'center' });
    } else if (kind === 'add' && site) {
      tab = 'devices';
      openCards.add(site.id);
      addDevice(site.id);
      await tick();
      document.querySelector('.box.form')?.scrollIntoView({ block: 'center' });
      document.querySelector('.box.form input')?.focus();
    } else if (kind === 'find' && site) {
      findIn(site.id);
    } else if (kind === 'scan') { // a DHCP server's detail: search its network
      const siteId = siteOf(draft.nodes, id);
      if (siteId) findIn(siteId, id);
    } else if (kind === 'clients') { // a new device in the change log: the client lists
      findStart = 'clients';
      findIn(null);
    } else if (kind === 'site' && site) {
      siteSettings(site.id, true);
    } else if (kind === 'newsite') {
      addSite();
    } else if (kind === 'alerts') { // the wizard's last step: "tell me when something goes down"
      tab = 'alerts';
    } else if (kind === 'update') { // the badge next to the version on the map
      tab = 'general';
      await tick();
      document.getElementById('update-section')?.scrollIntoView({ block: 'center' });
    } else if (kind === 'assistant') { // "set the assistant up" in the assistant's panel
      tab = 'assistant';
    }
  }

  // ------------------------------------------------------------ location cards
  const openCards = new SvelteSet(); // ids of opened cards
  let settingsOf = $state(null); // the card whose location settings are shown
  let query = $state('');
  let status = $state({});
  let reachOf = $state({}); // subnet → local | routed | unreachable | unknown
  let statusTimer = null;

  async function loadStatus() {
    try {
      status = await api.status();
    } catch { /* the cards just say less */ }
    clearTimeout(statusTimer);
    statusTimer = setTimeout(loadStatus, 30000);
  }
  onDestroy(() => clearTimeout(statusTimer));

  // a reload, a closed tab or the Mac app restarting its page: the browser asks
  // before unsaved changes are lost (leaving by "To map" asks in `close()`)
  $effect(() => {
    if (!unsaved) return;
    const ask = (e) => { e.preventDefault(); e.returnValue = ''; };
    window.addEventListener('beforeunload', ask);
    return () => window.removeEventListener('beforeunload', ask);
  });

  const genericInternet = $derived([t('wizard.defaults.internet'), 'Internet']);
  const summaries = $derived(draft ? Object.fromEntries(draft.sites.map((s) =>
    [s.id, siteSummary(s.id, $state.snapshot(draft.nodes), status, genericInternet)])) : {});
  // can LuNetka's host see each location's networks? asked once per subnet
  $effect(() => {
    for (const sum of Object.values(summaries)) {
      for (const net of sum.subnets) {
        if (net in untrack(() => reachOf)) continue;
        reachOf[net] = null;
        api.reach(net).then((r) => (reachOf[net] = r.reach)).catch(() => {});
      }
    }
  });
  const searching = $derived(!!query.trim());
  // the device whose form is open stays listed, whatever the search says
  const rowsOf = (siteId) => siteTree(draft.nodes, siteId).filter((r) => matchNode(r.node, query) || (!!editing && r.node.id === editingId));
  const newIn = (siteId) => !!editing && editingId === null && newSiteId === siteId;
  const cardOpen = (id) => searching || openCards.has(id) || (!!editing && editingId === null && newSiteId === id)
    || (finding && findSite === id) || settingsOf === id;

  function toggleCard(id) {
    if (newIn(id)) return; // a new device is being typed in it: closing would throw it away
    if (cardOpen(id)) {
      openCards.delete(id);
      if (settingsOf === id) settingsOf = null;
      if (finding && findSite === id) finding = false;
    } else openCards.add(id);
  }

  async function siteSettings(id, focus = false) {
    tab = 'devices';
    settingsOf = settingsOf === id && !focus ? null : id;
    openCards.add(id);
    if (!settingsOf) return;
    await tick();
    const el = document.querySelector(`[data-site="${CSS.escape(id)}"]`);
    el?.scrollIntoView({ block: 'center', behavior: 'smooth' });
    if (focus) { el?.focus(); el?.select(); }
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

  let edits = 0; // counts changes, so a save knows whether the draft moved while it ran
  const changed = () => { dirty = true; saved = false; edits += 1; };
  // what the save bar says: devices and locations changed, general values, typed
  // credentials, and a device form that is still open
  // An open device form counts only once something in it differs from how it was opened.
  let formBase = $state('');
  const formDirty = $derived(!!editing && fingerprint(formNode()) !== formBase);
  // the draft as Save would send it: with the open form applied
  const changes = $derived.by(() => {
    if (!draft || (!dirty && !formDirty)) return [];
    const next = $state.snapshot(draft);
    if (formDirty) {
      const node = formNode();
      const i = next.nodes.findIndex((n) => n.id === editingId);
      if (i >= 0) next.nodes[i] = node; else next.nodes.push(node);
    }
    return describeChanges(loadedConfig, next);
  });
  const changeCount = $derived(changes.length + (secretsDirty ? 1 : 0));
  const unsaved = $derived(dirty || secretsDirty || formDirty);
  let showChanges = $state(false); // the list of changes above the save bar
  const shown = (f, v) => (v === '' ? '—' : f.tr ? t(f.tr + v) : v);
  const loadedIds = $derived(new Set((loadedConfig?.nodes || []).map((n) => n.id)));
  let formRef = $state(null); // the open DeviceForm
  const nodeName = (id) => draft.nodes.find((n) => n.id === id)?.name || id;
  const nodesInSite = (siteId) => draft.nodes.filter((n) => siteOf(draft.nodes, n.id) === siteId);

  // ------------------------------------------------------------ devices
  function toForm(n) {
    const monitor = n.monitor ? { ...newMonitor(n.monitor.type), ...n.monitor } : null;
    if (monitor?.down_states) monitor.down_states = monitor.down_states.join(', ');
    return {
      ...structuredClone($state.snapshot(n)),
      parent: n.parent || '', site: n.site || '', address: n.address || '', meta: n.meta || '', tailscale: n.tailscale || '', pangolin: n.pangolin || '', mac: n.mac || '',
      link: { kind: n.link?.kind || 'cable', medium: n.link?.medium, mesh: !!n.link?.mesh, uplink_socket: n.link?.uplink_socket ?? '', label: n.link?.label || '', port: n.link?.port || '', socket: n.link?.socket ?? '' },
      monitor, fieldRows: Object.entries(n.fields || {}), loc: formSite(draft.nodes, n),
      ports: { lan: n.ports?.lan ?? '', sfp: n.ports?.sfp || '', wan: n.ports?.wan ?? '' },
    };
  }

  function edit(n) {
    editingId = n.id;
    editing = toForm(n);
    formBase = fingerprint(formNode());
  }

  let newSiteId = $state(null); // location the new-device form was opened from

  function addDevice(siteId = draft.sites[0]?.id) {
    editingId = null;
    newSiteId = siteId;
    editing = toForm({ id: '', type: 'server', name: '', parent: defaultParent(draft.nodes, siteId), site: siteId,
      monitor: { type: 'ping' } });
    editing.loc = siteId;
    formBase = fingerprint(formNode());
  }

  /** The open form as the config node it would become. */
  function formNode() {
    const form = applyFormSite(draft.nodes, $state.snapshot(editing));
    if (!form.parent && !form.site) form.site = draft.sites[0]?.id;
    if (editingId === null) form.id = uniqueId(form.name || form.type, new Set(draft.nodes.map((n) => n.id)), 'device');
    return cleanNode(form);
  }

  function applyEdit() {
    if (!formDirty) return (editing = null); // opened and confirmed untouched: nothing to save
    const node = formNode();
    if (editingId === null) draft.nodes.push(node);
    else draft.nodes[draft.nodes.findIndex((n) => n.id === editingId)] = node;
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
    siteSettings(id, true);
  }

  // scan the network of a location (an empty one gets a proposed tree, see Discover):
  // its router's subnet is suggested first, found devices join it under its router.
  // siteId null = the general search above the cards. The button toggles.
  async function findIn(siteId, server = null) {
    tab = 'devices';
    const again = finding && findSite === siteId;
    finding = false;
    if (again) return;
    await tick();
    findSite = siteId;
    findServer = server;
    finding = true;
    if (siteId) openCards.add(siteId);
    await tick();
    document.querySelector(`[data-find="${CSS.escape(siteId || '')}"]`)?.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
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
    if (settingsOf === deleting.id) settingsOf = null;
    deleting = null;
    changed();
  }

  function addLink() {
    const [a, b] = draft.nodes;
    if (a && b) draft.links.push({ a: a.id, b: b.id, kind: 'tailscale', label: '' });
    changed();
  }

  // ------------------------------------------------------------ save
  // One Save for everything: an open device form is applied first, then the config
  // is saved (when it changed), then what was typed into the credential forms.
  async function save() {
    if (editing && !formDirty) editing = null; // an untouched form has nothing to apply
    if (editing && !formRef?.tryApply()) {
      tab = 'devices';
      await tick();
      document.querySelector('.box.form')?.scrollIntoView({ block: 'center' });
      return;
    }
    busy = true;
    problems = [];
    let payload = null;
    try {
      if (dirty) {
        payload = $state.snapshot(draft);
        const at = edits;
        payload.links = payload.links.map((l) => (l.label ? l : { ...l, label: undefined }));
        payload.alerts = cleanAlerts(payload.alerts, payload.nodes);
        // saved elsewhere since this draft was loaded (a rename from the map, another tab)?
        const now = await api.adminConfig().catch(() => null);
        if (now?.config && loadedJson && JSON.stringify(now.config) !== loadedJson && !confirm(t('settings.changed_elsewhere'))) return;
        await api.saveConfig(payload, proposal ? 'assistant' : 'settings');
        setLoaded((await api.adminConfig().catch(() => null))?.config ?? payload);
        dirty = edits !== at; // edited while the save ran: that part is not saved yet
        if (proposal) markProposalSaved(sessionStorage, proposal.id);
        proposal = null;
      }
      payload = null;
      if (secretsDirty) await saveSecrets();
      saved = !dirty && !secretsDirty;
      onsaved?.();
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) return onloggedout?.();
      problems = e instanceof ApiError && e.issues.length
        ? e.issues.map((i) => ({ text: issueText(i), path: i.path, target: issueTarget(i.path, payload) }))
        : [{ text: t('app.api_error') }];
    } finally {
      busy = false;
    }
  }

  // a save error names its device: a click opens that device's form
  async function openProblem(target) {
    const n = draft.nodes.find((x) => x.id === target.id);
    if (!n || editing) return;
    tab = 'devices';
    query = '';
    openCards.add(siteOf(draft.nodes, n.id));
    edit(n);
    await tick();
    document.querySelector('.box.form')?.scrollIntoView({ block: 'center' });
  }

  async function discardAll() {
    if (!confirm(t('settings.discard'))) return;
    editing = null;
    problems = [];
    saved = false;
    try {
      if (proposal) await discardProposal();
      else await loadDraft();
      fillSecrets();
    } catch {
      problems = [{ text: t('app.api_error') }];
    }
  }

  // ------------------------------------------------------------ backup
  async function loadDraft() {
    const res = await api.adminConfig();
    draft = res.config;
    setLoaded(res.config);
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
    if (unsaved) return (importMsg = t('backup.unsaved_first'));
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

  // throws when the save fails (see save)
  async function saveSecrets() {
    const s = $state.snapshot(secrets);
    const token = mx.token.trim();
    stored = await api.saveSecrets({
      home_assistant: { url: s.home_assistant.url, token: s.home_assistant.token || null },
      truenas: { url: s.truenas.url, api_key: s.truenas.api_key || null },
      pangolin: { url: s.pangolin.url, org: s.pangolin.org, api_key: s.pangolin.api_key || null, verify_tls: s.pangolin.verify_tls },
      snmp: { community: s.snmp.community || null },
      unifi: { url: s.unifi.url, site: s.unifi.site, username: s.unifi.username, verify_tls: s.unifi.verify_tls,
        api_key: s.unifi.api_key || null, password: s.unifi.password || null },
      alerts: secretsPayload($state.snapshot(channels), [], SHOWN_FIELDS),
      assistant: { enabled: ai.enabled, model: ai.model, api_key: ai.key.trim() || null },
      metrics: { enabled: mx.enabled, token: token || null },
    });
    if (token) mxShown = token;
    fillSecrets();
  }

  // "Remove the saved token" and the like: at once, after a question (it cannot be undone);
  // what is typed in the forms stays as it is
  async function clearStored(body) {
    if (!confirm(t('settings.clear_confirm'))) return;
    const clean = !secretsDirty;
    try {
      stored = await api.saveSecrets(body);
      if (body.metrics) mxShown = '';
      if (clean) fillSecrets();
      else if (body.assistant) ai.enabled = false;
      onsaved?.();
    } catch {
      problems = [{ text: t('app.api_error') }];
    }
  }
  const clearSecret = (kind) => clearStored(kind === 'ha' ? { home_assistant: { token: '' } }
    : kind === 'pg' ? { pangolin: { api_key: '' } }
    : kind === 'snmp' ? { snmp: { community: '' } }
    : kind === 'unifi_key' ? { unifi: { api_key: '' } }
    : kind === 'unifi_password' ? { unifi: { password: '' } } : { truenas: { api_key: '' } });

  async function changePassword() {
    pwMsg = '';
    pwOk = false;
    const p = newPasswordProblems(pw.next, pw.confirm, 8);
    if (p.length) return (pwMsg = t(p[0], { min: 8 }));
    try {
      await api.changePassword(viaHa ? '' : pw.current, pw.next);
      pw = { current: '', next: '', confirm: '' };
      hasPassword = true;
      pwOk = true;
      pwMsg = t('settings.password_changed');
    } catch (e) {
      pwMsg = e instanceof ApiError && e.status === 401 ? t('login.wrong') : t('app.api_error');
    }
  }

  async function logoutOthers() {
    othersMsg = '';
    othersOk = false;
    if (!confirm(t('settings.logout_others_confirm'))) return;
    try {
      await api.logoutOthers();
      othersOk = true;
      othersMsg = t('settings.logout_others_done');
      loadSession();
    } catch {
      othersMsg = t('app.api_error');
    }
  }

  async function logout() {
    await api.logout();
    onloggedout?.();
  }

  function close() {
    if (unsaved && !confirm(t('settings.discard'))) return;
    onclose?.();
  }
</script>

<main class="panel wide">
  <div class="head">
    <h2>{t('settings.title')}</h2>
    <span class="spacer"></span>
    <button class="btn secondary" type="button" onclick={close}>{t('settings.to_map')}</button>
  </div>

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

    {#if proposalNote}<p class="hint note" role="status">✦ {proposalNote}</p>{/if}
    {#if proposal}
      <div class="box ai-prop" role="status">
        <b>✦ {t('proposal.settings_title')}</b>
        <p class="hint">{t('proposal.settings_hint')}</p>
        <ul>
          {#each proposal.changes.map((c) => changeLine(c, { t, names: proposal.names })) as l, i (i)}
            <li><span class="sign">{l.sign}</span>{l.text}</li>
          {/each}
        </ul>
        <div class="row-btns end">
          <button class="btn link small" type="button" onclick={discardProposal}>{t('proposal.discard')}</button>
        </div>
      </div>
    {/if}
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
      <div class="tools">
        <label class="search">
          <span class="sr-only">{t('sites.search_label')}</span>
          <input class="input" type="search" bind:value={query} placeholder={t('sites.search')} autocomplete="off" spellcheck="false" />
        </label>
        <button class="btn secondary small" type="button" onclick={() => { query = ''; addDevice(); }} disabled={!!editing || !draft.sites.length}>+ {t('wizard.site.add_device')}</button>
        <button class="btn secondary small" type="button" onclick={() => findIn(null)} disabled={!!editing}>
          {finding && !findSite ? t('discover.hide') : `🔍 ${t('discover.find_short')}`}</button>
      </div>
      {#if finding && !findSite}<div data-find=""><Discover bind:draft bind:jobId={scanJobs['']} site={null} start={findStart} onchange={changed} /></div>{/if}

      <div class="cards">
        {#each draft.sites as s, i (s.id)}
          {@const rows = rowsOf(s.id)}
          {#if !searching || rows.length || newIn(s.id)}
            <SiteCard site={s} summary={summaries[s.id]} reach={siteReach(summaries[s.id], reachOf)}
              open={cardOpen(s.id)} forced={searching} disabled={!!editing}
              ontoggle={() => toggleCard(s.id)} onfind={() => findIn(s.id)}
              onadd={() => { openCards.add(s.id); addDevice(s.id); }} onsettings={() => siteSettings(s.id)}>
              {#if settingsOf === s.id}
                <div class="site-set">
                  <label class="field"><span>{t('wizard.sites.name')}</span>
                    <input class="input" bind:value={s.name} oninput={changed} data-site={s.id} /></label>
                  <label class="field"><span>{t('settings.position')}</span>
                    <select class="input" value={s.position || 'top'} onchange={(e) => { s.position = e.currentTarget.value; changed(); }}>
                      <option value="top">{t('settings.position_top')}</option>
                      <option value="bottom">{t('settings.position_bottom')}</option>
                    </select></label>
                  <div class="set-acts">
                    {#if siteCount(s.id)}
                      <button class="btn link del" type="button" onclick={() => (deleting = { id: s.id, typed: '' })}
                        disabled={deleting?.id === s.id}>{t('settings.site_delete', { count: siteCount(s.id) })}</button>
                    {:else}
                      <button class="btn link del" type="button"
                        onclick={() => { draft.sites.splice(i, 1); settingsOf = null; changed(); }}>{t('sites.remove')}</button>
                    {/if}
                    <span class="spacer"></span>
                    <button class="btn secondary small" type="button" onclick={() => (settingsOf = null)}>{t('common.done')}</button>
                  </div>
                  <p class="hint">{t('settings.sites_hint')}</p>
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
              {/if}
              {#if finding && findSite === s.id}
                <div class="find-in" data-find={s.id}>
                  <div class="find-head"><b>{t('sites.find_title', { site: s.name })}</b>
                    <button class="btn link small" type="button" onclick={() => (finding = false)}>{t('discover.hide')}</button></div>
                  <Discover bind:draft bind:jobId={scanJobs[s.id]} site={s.id} server={findServer} onchange={changed} />
                </div>
              {/if}
              {#if newIn(s.id)}
                <h4 class="new">{t('settings.new_device')}</h4>
                <DeviceForm bind:this={formRef} bind:node={editing} nodes={draft.nodes} sites={draft.sites} onapply={applyEdit} oncancel={() => (editing = null)} />
              {/if}
              {#if !rows.length && !newIn(s.id)}
                <p class="hint">{t('settings.site_empty')}</p>
              {/if}
              {#each rows as { node: n, depth } (n.id)}
                {#if editing && editingId === n.id}
                  <DeviceForm bind:this={formRef} bind:node={editing} nodes={draft.nodes} sites={draft.sites}
                    onapply={applyEdit} oncancel={() => (editing = null)} ondelete={deleteNode} />
                {:else}
                  {@const st = n.monitor ? stateOf(status[n.id]) : null}
                  <div class="item dev" style="--depth: {searching ? 0 : Math.min(depth, 6)}">
                    <span class="ic">{@html NODE_ICONS[n.type] || NODE_ICONS.other}</span>
                    <span class="nm"><b>{#if n.monitor}<i class="dot {st || 'pending'}" aria-hidden="true"></i>{/if}{n.name}{#if proposalChanged.has(n.id)}<span class="ai-mark" title={t('proposal.changed_mark')}>✦</span>{/if}</b>
                      <small>{n.parent ? t('settings.via', { parent: nodeName(n.parent) }) : t('settings.root')}{n.address ? ` · ${n.address}` : ''}</small></span>
                    {#if !loadedIds.has(n.id)}<span class="tag fresh">{t('settings.new_mark')}</span>{/if}
                    <span class="tag">{t(`monitor.${n.monitor?.type || 'none'}`)}</span>
                    <button class="btn secondary small" type="button" onclick={() => edit(n)} disabled={!!editing}
                      aria-label="{t('common.edit')}: {n.name}">{t('common.edit')}</button>
                  </div>
                {/if}
              {/each}
            </SiteCard>
          {/if}
        {/each}
        {#if searching && !draft.sites.some((s) => rowsOf(s.id).length)}
          <p class="hint">{t('sites.no_match', { query: query.trim() })}</p>
        {/if}
      </div>
      <button class="btn secondary small add-site" type="button" onclick={addSite} disabled={!!editing}>+ {t('wizard.sites.add')}</button>


      <details class="extra" bind:open={linksOpen}>
        <summary><b>{t('settings.tabs.links')}</b><small>{draft.links.length}</small></summary>
        <p class="hint">{t('settings.links_hint')}</p>
        {#each draft.links as l, i (i)}
          <div class="item">
            <select class="input" bind:value={l.a} onchange={changed}>{#each draft.nodes as n (n.id)}<option value={n.id}>{n.name}</option>{/each}</select>
            <span>↔</span>
            <select class="input" bind:value={l.b} onchange={changed}>{#each draft.nodes as n (n.id)}<option value={n.id}>{n.name}</option>{/each}</select>
            <select class="input" value={linkLook(l)} onchange={(e) => { Object.assign(l, lookFields(e.currentTarget.value)); changed(); }}>
              {#each LINK_LOOKS as k (k)}<option value={k}>{t(`link.${k}`)}</option>{/each}
            </select>
            <input class="input" bind:value={l.label} oninput={changed} placeholder={t('settings.link_label')} />
            <button class="btn link" type="button" aria-label={t('common.remove')} title={t('common.remove')} onclick={() => { draft.links.splice(i, 1); changed(); }}>×</button>
          </div>
        {/each}
        <button class="btn secondary small" type="button" onclick={addLink} disabled={draft.nodes.length < 2}>+ {t('settings.add_link')}</button>
      </details>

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
        <label class="field"><span>{t('settings.absent_days')}</span>
          <input class="input" type="number" min="1" max="365" placeholder="14" value={draft.absent_days ?? ''}
            oninput={(e) => { draft.absent_days = e.currentTarget.valueAsNumber || null; changed(); }} />
          <small>{t('settings.absent_days_hint')}</small></label>
      </div>

      <h3 id="update-section">{t('update.title')}{#if update?.current}<small class="ver"> · LuNetka {update.current}</small>{/if}</h3>
      {#if update && !update.supported}
        <p class="hint">{t(update.install === 'macos' ? 'update.by_app' : 'update.not_release', { current: update.current })}</p>
      {:else}
        <label class="check"><input type="checkbox" checked={draft.update_check !== false}
          onchange={(e) => { draft.update_check = e.currentTarget.checked; changed(); }} />{t('update.check')}</label>
        <p class="hint">{t('update.hint')}</p>
        {#if update?.newer}
          <p class="box" role="status">⬆ {t('update.available', { version: update.latest, current: update.current })}
            <a href={`https://github.com/oskar-stierand/LuNetka/releases/tag/v${encodeURIComponent(update.latest)}`}
              target="_blank" rel="noopener noreferrer">{t('update.notes')}</a><br />
            {t(UPDATE_HOW.includes(update.install) ? `update.how_${update.install}` : 'update.how')}
            {#if update.install === 'homeassistant'}
              <!-- in the sidebar panel the link leaves the frame; from the LAN address only Home Assistant's own redirect knows where it runs -->
              <a href={viaHa ? '/config/updates' : 'https://my.home-assistant.io/redirect/updates/'}
                target={viaHa ? '_top' : '_blank'} rel="noopener noreferrer">{t('update.open_ha')}</a>
            {/if}</p>
        {:else if update?.enabled && update.latest}
          <p class="hint">✓ {t('update.up_to_date', { current: update.current })}</p>
        {/if}
        {#if update?.enabled && update.checked_at}
          <!-- a failed check keeps the previous answer: the time says how old it is -->
          <p class="hint">{t('update.checked', { when: new Intl.DateTimeFormat(locale(), { dateStyle: 'long', timeStyle: 'short' }).format(new Date(update.checked_at * 1000)) })}</p>
        {/if}
      {/if}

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
          {#if stored?.pangolin?.api_key_set}<button class="btn link" type="button" onclick={() => clearSecret('pg')}>{t('settings.clear_pg')}</button>{/if}
          {#if stored?.snmp?.community_set}<button class="btn link" type="button" onclick={() => clearSecret('snmp')}>{t('settings.clear_snmp')}</button>{/if}
          {#if stored?.unifi?.api_key_set}<button class="btn link" type="button" onclick={() => clearSecret('unifi_key')}>{t('settings.clear_unifi_key')}</button>{/if}
          {#if stored?.unifi?.password_set}<button class="btn link" type="button" onclick={() => clearSecret('unifi_password')}>{t('settings.clear_unifi_password')}</button>{/if}
        </span>
      </div>
      <MetricsForm bind:form={mx} {stored} shown={mxShown} onclear={clearStored} />

    {:else if tab === 'assistant'}
      <AssistantForm bind:form={ai} {stored} onclear={clearStored} />

    {:else if tab === 'alerts'}
      <AlertsForm bind:draft bind:form={channels} {stored} onchange={changed} onclear={clearStored} />

    {:else if tab === 'security'}
      <h3>{t('settings.change_password')}</h3>
      <div class="narrow">
        {#if viaHa}<p class="hint">{t(hasPassword ? 'settings.ingress_hint' : 'settings.ingress_no_password')}</p>{/if}
        {#if !viaHa}<PasswordInput bind:value={pw.current} label={t('settings.current_password')} autocomplete="current-password" />{/if}
        <PasswordInput bind:value={pw.next} label={t('settings.new_password')} autocomplete="new-password" />
        <PasswordInput bind:value={pw.confirm} label={t('wizard.password.confirm')} autocomplete="new-password" />
        <SavePasswordNotice />
        {#if pwMsg}<p class={pwOk ? 'ok-msg' : 'problems'}>{pwMsg}</p>{/if}
        <button class="btn" type="button" onclick={changePassword} disabled={(!viaHa && !pw.current) || !pw.next}>{t('settings.change_password')}</button>
        {#if !viaHa}<p class="hint">{t('settings.forgot_hint')}</p>{/if}
      </div>
      {#if !viaHa}
      <h3>{t('settings.session')}</h3>
      <div class="narrow">
        {#if expiresText}<p class="hint">{t('settings.session_until', { date: expiresText })}</p>{/if}
        <div class="session-actions">
          <button class="btn secondary" type="button" onclick={logout}>{t('settings.logout')}</button>
          <button class="btn secondary" type="button" onclick={logoutOthers}>{t('settings.logout_others')}</button>
        </div>
        <p class="hint">{t('settings.logout_others_hint')}</p>
        {#if othersMsg}<p class={othersOk ? 'ok-msg' : 'problems'}>{othersMsg}</p>{/if}
      </div>
      {/if}
    {/if}
  {/if}
</main>

{#if draft}
  <!-- one Save for the whole of Settings, stuck to the bottom edge of the window -->
  <div class="savebar" class:dirty={unsaved} role="region" aria-label={t('common.save')}>
    <div class="inner">
      {#if problems.length}
        <ul class="problems" role="alert">
          {#each problems as p, i (i)}
            <li>{#if p.target}<button class="btn link where" type="button" onclick={() => openProblem(p.target)}>{p.target.name}</button>{p.target.labelKey ? ` · ${t(p.target.labelKey)}` : ''}: {/if}{p.text}{#if p.path && !p.target} ({p.path}){/if}</li>
          {/each}
        </ul>
      {/if}
      {#if showChanges && changeCount}
        <ul class="changes" id="savebar-changes">
          {#each changes as c, i (i)}
            <li>
              {#if c.what === 'node' || c.what === 'site'}
                <b>{c.name}</b> <span class="op {c.op}">{t(`settings.change.${c.op}`)}</span>{#each c.fields.filter((f) => f.labelKey) as f, j (f.key)}{j ? ', ' : ': '}{t(f.labelKey)}{#if f.from !== undefined}&nbsp;<span class="val">({shown(f, f.from)} → {shown(f, f.to)})</span>{/if}{/each}
              {:else if c.what === 'general'}
                <b>{t(c.labelKey)}</b>{#if c.from !== undefined}: <span class="val">{shown(c, c.from)} → {shown(c, c.to)}</span>{/if}
              {:else}
                <b>{t(`settings.tabs.${c.what}`)}</b>
              {/if}
            </li>
          {/each}
          {#if secretsDirty}<li><b>{t('settings.tabs.integrations')}</b></li>{/if}
        </ul>
      {/if}
      <div class="line">
        {#if unsaved}
          {#if changeCount}
            <button class="what more" type="button" aria-expanded={showChanges} aria-controls="savebar-changes" onclick={() => (showChanges = !showChanges)}>
              <i class="pip" aria-hidden="true"></i>{t('settings.unsaved_count', { count: changeCount })}<span class="chev" aria-hidden="true">›</span></button>
          {:else}
            <span class="what" role="status"><i class="pip" aria-hidden="true"></i>{t('settings.unsaved')}</span>
          {/if}
          {#if formDirty}<small>{t('settings.unsaved_form')}</small>{/if}
        {:else if saved}
          <span class="ok-msg" role="status">✓ {t('settings.saved')}</span>
        {:else}
          <span class="calm">{t('settings.none_unsaved')}</span>
        {/if}
        <span class="spacer"></span>
        <button class="btn link" type="button" onclick={discardAll} disabled={!unsaved || busy}>{t('settings.discard_btn')}</button>
        <button class="btn" type="button" onclick={save} disabled={!unsaved || busy}>{busy ? t('settings.saving') : t('common.save')}</button>
      </div>
    </div>
  </div>
{/if}

<style>
  .wide { max-width: 900px; margin-bottom: 96px; }
  .savebar { position: fixed; left: 0; right: 0; bottom: 0; z-index: 40; background: var(--panel); border-top: 1px solid var(--line);
    box-shadow: 0 -6px 18px rgba(0, 0, 0, 0.35); padding: 10px 16px calc(10px + env(safe-area-inset-bottom)); }
  .savebar.dirty { border-top-color: var(--amber); }
  .savebar .inner { max-width: 900px; margin: 0 auto; }
  .savebar .line { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
  .savebar .what { color: var(--amber); font-size: 13px; font-weight: 600; }
  .savebar .more { background: none; border: 0; padding: 0; font-family: inherit; cursor: pointer; }
  .savebar .more:focus-visible { outline: 2px solid var(--accent); outline-offset: 3px; border-radius: 4px; }
  .savebar .chev { display: inline-block; margin-left: 7px; transform: rotate(-90deg); transition: transform .15s; }
  .savebar .more[aria-expanded='true'] .chev { transform: rotate(90deg); }
  .savebar .changes { list-style: none; margin: 0 0 8px; padding: 0 0 8px; border-bottom: 1px solid var(--line); max-height: 34vh; overflow: auto; font-size: 13px; }
  .savebar .changes li { padding: 3px 0; overflow-wrap: anywhere; }
  .savebar .op { color: var(--muted); }
  .savebar .op.added { color: var(--green); }
  .savebar .op.removed { color: var(--red); }
  .savebar .val { color: var(--muted); }
  .savebar small { color: var(--muted); font-size: 12px; }
  .savebar .calm { color: var(--muted); font-size: 13px; }
  .savebar .problems { margin: 0 0 8px; max-height: 30vh; overflow: auto; }
  .savebar .where { color: inherit; font-weight: 600; text-decoration: underline; padding: 0; }
  .pip { display: inline-block; width: 8px; height: 8px; border-radius: 50%; background: var(--amber); margin-right: 8px; }
  .tag.fresh { color: var(--accent); border-color: var(--accent); }
  .session-actions { display: flex; gap: 10px; flex-wrap: wrap; margin: 4px 0 8px; }
  .head { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; margin-bottom: 8px; }
  .head h2 { margin: 0; }
  .spacer { flex: 1; }
  .badge { font-size: 12px; color: var(--amber); }
  .tabs { display: flex; gap: 4px; border-bottom: 1px solid var(--line); margin: 14px 0 18px; flex-wrap: wrap; }
  .tab { background: none; border: 0; border-bottom: 2px solid transparent; color: var(--muted); padding: 8px 12px; cursor: pointer; font: inherit; }
  .tab.on { color: var(--text); border-bottom-color: var(--accent); }
  /* "Extra links": a folded section under the locations */
  .extra { margin-top: 16px; border-top: 1px solid var(--line); }
  .extra summary { cursor: pointer; display: flex; align-items: baseline; gap: 10px; padding: 11px 0; font-size: 13.5px; list-style: none; }
  .extra summary::-webkit-details-marker { display: none; }
  .extra summary::before { content: '›'; color: var(--muted); display: inline-block; width: 10px; transition: transform .15s; }
  .extra[open] summary::before { transform: rotate(90deg); }
  .extra summary small { color: var(--muted); font-size: 12px; }
  .extra summary:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; border-radius: 4px; }
  .item { display: flex; align-items: center; gap: 10px; padding: 8px 0; border-bottom: 1px solid var(--line); }
  .item .input { flex: 1; min-width: 0; }
  .item .pos { flex: 0 0 170px; }
  .del, .btn.link.del { color: var(--red); }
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
  .tools { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; margin-bottom: 14px; }
  .search { flex: 1; min-width: 200px; }
  .search .input { width: 100%; box-sizing: border-box; }
  .cards { display: flex; flex-direction: column; gap: 12px; margin-bottom: 14px; }
  .item.dev { padding-left: calc(var(--depth) * 18px); }
  .item.dev:last-child { border-bottom: 0; }
  .dot { width: 7px; height: 7px; border-radius: 50%; display: inline-block; margin-right: 7px; vertical-align: 1px; background: var(--grey); }
  .dot.online { background: var(--green); }
  .dot.down { background: var(--red); }
  .site-set { display: grid; grid-template-columns: 1fr 200px; gap: 0 12px; padding: 8px 0 4px; border-bottom: 1px solid var(--line); margin-bottom: 4px; }
  .site-set .set-acts, .site-set .hint { grid-column: 1 / -1; }
  .set-acts { display: flex; align-items: center; gap: 10px; }
  .find-in { padding: 8px 0 0; }
  .find-head { display: flex; justify-content: space-between; align-items: baseline; margin-bottom: 8px; font-size: 13px; }
  .add-site { margin-bottom: 8px; }
  .sr-only { position: absolute; width: 1px; height: 1px; padding: 0; margin: -1px; overflow: hidden; clip: rect(0 0 0 0); white-space: nowrap; border: 0; }
  @media (max-width: 760px) {
    .site-set { grid-template-columns: 1fr; }
    .item.dev { padding-left: calc(var(--depth) * 10px); }
    .item.dev .tag { display: none; }
  }
  h4.new { font-size: 13px; margin: 4px 0 6px; color: var(--accent); }
  .ts-sugg { border-color: var(--ts); }
  .ts-sugg .item:last-child { border-bottom: 0; }
  .row-btns { display: flex; gap: 8px; flex-wrap: wrap; margin-bottom: 12px; }
  a.btn { text-decoration: none; display: inline-flex; align-items: center; }
  .ai-prop { border-color: rgba(74, 168, 255, 0.45); margin-bottom: 14px; }
  .ai-prop ul { list-style: none; margin: 6px 0 0; padding: 0; font-size: 13px; line-height: 1.5; }
  .ai-prop li { display: flex; gap: 6px; overflow-wrap: anywhere; }
  .ai-prop .sign { font-family: ui-monospace, Menlo, monospace; font-weight: 700; width: 12px; flex: none; text-align: center; color: var(--accent); }
  .row-btns.end { justify-content: flex-end; margin: 6px 0 0; }
  .ai-mark { color: var(--accent); font-weight: 400; margin-left: 4px; }
  .note { margin: 0 0 12px; }
  h3 .ver { font-weight: 400; font-size: 12.5px; opacity: .7; }
</style>
