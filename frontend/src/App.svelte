<script>
  import { onMount, untrack } from 'svelte';
  import { api, ApiError, setDemo } from './lib/api.js';
  import { demoFeatures, leaveRoute, readDemo, writeDemo, aiPanel } from './lib/demo.js';
  import { initLanguage, locale, t } from './lib/i18n.svelte.js';
  import Header from './components/Header.svelte';
  import Legend from './components/Legend.svelte';
  import TopologyMap from './components/TopologyMap.svelte';
  import Drawer from './components/Drawer.svelte';
  import { portPlan, socketOf } from './lib/sockets.js';
  import ConfigErrors from './components/ConfigErrors.svelte';
  import Login from './components/Login.svelte';
  import Wizard from './components/setup/Wizard.svelte';
  import Settings from './components/settings/Settings.svelte';
  import { needsAction } from './lib/tailnet.js';
  import { meshRoles } from './lib/links.js';
  import { whoami, directUrl } from './lib/speedtest.js';
  import SpeedTest from './components/SpeedTest.svelte';
  import AssistantPanel from './components/AssistantPanel.svelte';
  import { PEEK_CLOSE_MS, PEEK_OPEN_MS, canHover, peekNext } from './lib/peek.js';
  import ReviewPanel from './components/ReviewPanel.svelte';
  import SummaryPanel from './components/SummaryPanel.svelte';
  import { renamed } from './lib/rename.js';
  import { changeLink, connect, connectOwn, joinSite, putBack, unplug } from './lib/wiring.js';
  import { siteOf } from './lib/editing.js';
  import ChangeLog from './components/ChangeLog.svelte';
  import Devices from './components/Devices.svelte';
  import { linkedNode } from './lib/devices.js';
  import { needsHaPanel } from './lib/access.js';
  import { DEMO_UNREAD, MAX_KEEP, badge, latestId, mergeEntries, readSeen, startSeen, unreadCount, writeSeen } from './lib/netlog.js';

  initLanguage(null); // browser / saved language until the config is known

  let phase = $state('loading'); // loading | api_error | host (unknown Host name) | ready (data loaded)
  let data = $state(null); // /api/config
  let auth = $state(null); // /api/auth
  let prefill = $state(null); // a check to fill into the device editor (from the port scan)
  let route = $state(location.hash || '#/'); // #/  #/settings  #/settings/<device id>  #/login
  let status = $state({});
  let live = $state(null);
  let lastUpdate = $state(null);
  let selected = $state(null);
  let me = $state(null); // /api/speedtest/whoami: which device this browser is
  let speedOpen = $state(false);
  let stPanel = $state(null);
  // the speed test window: Esc closes it, and it takes the focus when it opens
  $effect(() => {
    if (!speedOpen || !stPanel) return;
    stPanel.focus();
    const esc = (e) => { if (e.key === 'Escape') speedOpen = false; };
    document.addEventListener('keydown', esc);
    return () => document.removeEventListener('keydown', esc);
  });
  // The left slot holds one panel at a time: the AI assistant or the network review
  // (they replace each other, like tabs of one side panel). On a desktop it can be
  // open together with the device drawer on the right; on a phone only one panel shows.
  // or the weekly summary (#/summary, #/summary/<id>)
  let left = $state(null); // null | 'assistant' | 'review' | 'summary'
  const aiOpen = $derived(left === 'assistant');
  const reviewOpen = $derived(left === 'review');
  const summaryOpen = $derived(left === 'summary');
  let summaryPick = $state(null); // the summary id to show (else the newest)
  // aiNode = device in context; aiBack = phone only, the device detail it was opened
  // from (the drawer was closed); aiFromReview = "Explain with AI" opened it: ← back to the review
  let aiNode = $state(null);
  let aiBack = $state(null);
  let aiFromReview = $state(false);
  let aiPrompt = $state(null); // {text, n}: a question the panel sends at once (the review's "Explain with AI")
  // demo mode (lib/demo.js): demoFrom = where the in-app demo was opened ('wizard' | 'settings'),
  // kept for this tab; auth.demo = the whole server is a LUNETKA_DEMO demo
  const session = typeof sessionStorage === 'undefined' ? null : sessionStorage;
  let demoFrom = $state(readDemo(session));
  const can = $derived(demoFeatures({ local: !!demoFrom, server: !!auth?.demo, auth }));
  const canAsk = $derived(can.ai);
  // the AI button and panel show even when the assistant is off: then with how to turn it on
  const aiMode = $derived(aiPanel(can, auth));
  const phone = () => window.matchMedia('(max-width: 760px)').matches;

  function openAssistant(nodeId = null) {
    if (route.startsWith('#/summary')) go('#/'); // the left slot: the summary gives way
    aiPeek = null; // a peek sets itself again right after (peekEvent)
    aiNode = nodeId;
    aiBack = null;
    aiFromReview = false;
    if (phone() && selected) {
      aiBack = selected;
      selected = null;
    }
    if (phone()) closeLog(); // one panel at a time on a phone
    left = 'assistant';
  }

  function explainReview() {
    aiPrompt = { text: t('review.ai_prompt'), n: Date.now() };
    openAssistant(null);
    aiFromReview = true;
  }

  // repeated outages: the drawer's and the summary's "Explain with AI"
  function explainOutages(id = null) {
    aiPrompt = { text: id ? t('outages.ai_prompt', { name: nameOf(id) }) : t('outages.ai_prompt_all'), n: Date.now() };
    openAssistant(id);
  }

  function openSummary(id = null) {
    if (phone()) {
      selected = null;
      closeLog();
    }
    summaryPick = id;
    left = 'summary';
    go(id ? `#/summary/${encodeURIComponent(id)}` : '#/summary');
  }

  function toggleSummary() {
    if (left === 'summary') return closeLeft();
    openSummary(null);
  }

  function toggleReview() {
    if (left === 'review') return (left = null);
    if (route.startsWith('#/summary')) go('#/');
    if (phone()) {
      selected = null;
      closeLog();
    }
    left = 'review';
  }

  function closeLeft() {
    if (left === 'summary' && route.startsWith('#/summary')) go('#/');
    left = null;
    aiBack = null;
    aiFromReview = false;
    peekEvent('closed');
  }

  // the chat peeks out from the left edge (lib/peek.js); null = opened the normal way
  let aiPeek = $state(null);
  let peekTimer = null;
  const hover = canHover();
  function peekEvent(event) {
    clearTimeout(peekTimer);
    const next = peekNext(aiPeek, event, left === null);
    if (next.action === 'open') openAssistant(null); // resets aiPeek: the mode is set after
    if (next.action === 'close') closeLeft();
    aiPeek = next.mode;
  }
  // the timers live here; peekNext only decides
  const peekLater = (event, ms) => {
    clearTimeout(peekTimer);
    peekTimer = setTimeout(() => peekEvent(event), ms);
  };
  // an unused peek: watch where the pointer is (pointerleave on the panel is not
  // reliable when the panel slid in under a pointer that has not moved yet)
  let peekAway = false;
  function onpeekmove(e) {
    if (aiPeek !== 'peek') return (peekAway = false);
    const r = document.querySelector('aside.ai')?.getBoundingClientRect();
    const away = !!r && e.clientX > r.right + 4;
    if (away && !peekAway) peekLater('leave', PEEK_CLOSE_MS);
    if (!away && peekAway) clearTimeout(peekTimer);
    peekAway = away;
  }

  function selectNode(id) {
    if (phone()) left = null;
    selected = id;
  }

  // ---- the network change log (the bell; lib/netlog.js, components/ChangeLog.svelte)
  // App keeps the entries so the bell counts live while the panel is closed: the first
  // page when the map opens, then what is newer after every status refresh. "Read" is
  // per browser (localStorage). The panel shares the right side with the device drawer:
  // a device opened from the log hides the log, and the drawer's "← back" shows it again.
  const storage = typeof localStorage === 'undefined' ? null : localStorage;
  let logOpen = $state(false);
  let logEntries = $state([]);
  let logMore = $state(false);
  let logLoading = $state(false);
  let logError = $state(false);
  let logSeen = $state(null); // highest id read in this browser
  let logSeenBefore = $state(null); // the mark when the log was opened: newer entries are highlighted
  let logRepeats = $state({}); // {device: outages in 7 days} with repeated outages (backend/outages.py)
  const logUnread = $derived(unreadCount(logEntries, logSeen));

  // The header's buttons (Header.svelte lays them out: text, icons only or a ☰ menu
  // with only the `primary` ones left in the row, whatever fits).
  const headerActions = $derived.by(() => {
    const map = phase === 'ready' && screen === 'ready';
    const a = [];
    if (map && aiMode) a.push({ id: 'ai', icon: '✦', label: t('assistant.open'), primary: true, expanded: aiOpen,
      onclick: () => (aiOpen ? closeLeft() : openAssistant(null)) });
    if (map && can.review) a.push({ id: 'review', icon: '◎', label: t('review.open'), expanded: reviewOpen, onclick: toggleReview });
    if (map && can.review) a.push({ id: 'summary', icon: '▤', label: t('summary.open'), expanded: summaryOpen, onclick: toggleSummary });
    if (map) a.push({ id: 'devices', icon: '▦', label: t('devices.open'), onclick: () => go('#/devices') });
    if (map && can.speedtest) a.push({ id: 'speed', icon: '⏱', label: t('speedtest.run'), expanded: speedOpen,
      onclick: () => (speedOpen = !speedOpen) });
    if (phase === 'ready' && (screen === 'ready' || screen === 'log') && can.log) a.push({
      id: 'log', icon: '🔔', label: t('log.title'), iconOnly: true, primary: true, expanded: logOpen && !selected,
      badge: logUnread ? badge(logUnread) : null, onclick: openLog,
      aria: logUnread ? `${t('log.title')}: ${t('log.unread', { count: badge(logUnread) })}` : t('log.title') });
    if (phase === 'ready' && (screen === 'ready' || screen === 'error') && can.settings) a.push(auth.logged_in
      ? { id: 'settings', icon: '⚙', label: t('settings.title'), onclick: () => go('#/settings') }
      : { id: 'login', icon: null, label: t('login.open'), onclick: () => go('#/settings') });
    return a;
  });

  async function loadLog() {
    logLoading = true;
    logError = false;
    try {
      const res = await api.changes();
      logEntries = mergeEntries([], res.entries);
      logMore = res.more;
      logRepeats = res.repeats || {};
      logSeen = startSeen(readSeen(storage, can.on), logEntries, can.on ? DEMO_UNREAD : 0);
      writeSeen(storage, logSeen, can.on);
      logSeenBefore ??= logSeen;
    } catch {
      logError = true;
    } finally {
      logLoading = false;
    }
  }

  async function loadNewerLog() {
    if (logSeen == null) return loadLog(); // the first page never arrived
    try {
      const res = await api.changes({ after: latestId(logEntries) || null });
      // (never fewer than are shown: "Show older" pages would be cut off again)
      if (res.entries.length) logEntries = mergeEntries(logEntries, res.entries, Math.max(MAX_KEEP, logEntries.length));
      logRepeats = res.repeats || logRepeats;
      logError = false;
    } catch {
      /* the next refresh tries again; the status line already says the API is away */
    }
  }

  async function loadOlderLog() {
    const oldest = logEntries[logEntries.length - 1]?.id;
    logLoading = true;
    try {
      const res = await api.changes({ before: oldest ?? null });
      logEntries = mergeEntries(logEntries, res.entries, Infinity);
      logMore = res.more;
    } catch {
      logError = true;
    } finally {
      logLoading = false;
    }
  }

  function markLogRead() {
    logSeen = Math.max(logSeen ?? 0, latestId(logEntries));
    writeSeen(storage, logSeen, can.on);
  }

  function openLog() {
    if (route === '#/log') { // the page: back to the map with the panel
      go('#/');
      logOpen = false;
    }
    if (logOpen && !selected) return closeLog();
    if (phone()) left = null;
    selected = null;
    if (!logOpen) logSeenBefore = logSeen;
    logOpen = true;
  }

  function closeLog() {
    if (!logOpen) return;
    logOpen = false;
    markLogRead(); // what was on screen has been seen
  }

  // a device from the log: its drawer, with "← Change log" back
  function selectFromLog(id) {
    if (route === '#/log') {
      markLogRead();
      go('#/');
      logSeenBefore = logSeen;
      logOpen = true;
    }
    selectNode(id);
  }

  // rename from the drawer: the saved config (not a Settings draft: Settings is
  // another screen) with one name changed, saved whole like Settings does
  async function renameNode(id, name) {
    let cfg;
    try {
      const res = await api.adminConfig();
      cfg = res.state === 'error' ? null : renamed(res.config, id, name);
    } catch (e) {
      throw { key: e instanceof ApiError && e.status === 401 ? 'rename.login' : 'rename.failed' };
    }
    if (!cfg) throw { key: 'rename.gone' };
    try {
      await api.saveConfig(cfg, 'rename');
    } catch (e) {
      throw { key: e instanceof ApiError && e.status === 401 ? 'rename.login' : 'rename.failed' };
    }
    await load();
  }

  // a cable plugged elsewhere on the map (its wiring mode): {id, to} | {id, own: port} |
  // {id, join: true} into the location of its new parent | {id, unplug: true} | {link, end, to} an
  // end of an extra link, without `to` the link is removed | {back: […]} undo. Works on the saved
  // config like a rename. → {before, …what was done, for the bar}; throws {key}
  async function wire(change) {
    let done;
    try {
      const res = await api.adminConfig();
      const cfg = res.state === 'error' ? null : res.config;
      done = cfg && (change.back ? putBack(cfg, change.back) : change.join ? joinSite(cfg, change.id)
        : change.link ? changeLink(cfg, change.link, change.end, change.to)
          : change.unplug ? unplug(cfg, change.id)
            : change.own ? connectOwn(cfg, change.id, change.own) : connect(cfg, change.id, change.to));
      if (done) await api.saveConfig(done.config, 'map');
    } catch (e) {
      throw { key: e instanceof ApiError && e.status === 401 ? 'wire.login' : 'wire.failed' };
    }
    await load();
    if (!done) throw { key: 'wire.gone' };
    if (change.back) return { undone: true };
    const list = done.config.nodes;
    const named = (id) => list.find((x) => x.id === id)?.name || id;
    if (change.link) {
      const { a, b } = change.link;
      return change.to ? { before: done.before, name: named(change.end === 'a' ? b : a), to: named(change.to) }
        : { before: done.before, name: `${named(a)} – ${named(b)}`, unplugged: true };
    }
    if (change.unplug) return { before: done.before, name: named(change.id), unplugged: true };
    const n = list.find((x) => x.id === change.id);
    const own = siteOf(list, n.id);
    const there = siteOf(list, n.parent);
    return {
      id: n.id, before: done.before, name: n.name, port: change.own || n.link?.socket || null,
      own: !!change.own, to: change.own ? n.name : change.join ? null : list.find((x) => x.id === n.parent).name,
      site: change.join || own !== there ? done.config.sites.find((s) => s.id === there)?.name || there : null, joined: !!change.join,
    };
  }

  // the answer to a device's new IP address (the drawer and the change log); throws {key}
  async function answerAddress(id, body) {
    try {
      await api.answerAddress(id, body);
    } catch (e) {
      const stale = e instanceof ApiError && e.status === 409;
      if (stale) await loadStatus();
      throw { key: stale ? 'address.gone' : e instanceof ApiError && e.status === 401 ? 'rename.login' : 'address.failed' };
    }
    if (body.action === 'accept') await load();
    await loadStatus();
    if (logKey) loadNewerLog();
  }

  // keep or remove a device long out of the network (the drawer and the change log); throws {key}
  async function answerAbsence(id, body) {
    try {
      await api.answerAbsence(id, body);
    } catch (e) {
      const stale = e instanceof ApiError && e.status === 409;
      if (stale) await loadStatus();
      throw { key: stale ? 'address.gone' : e instanceof ApiError && e.status === 401 ? 'rename.login' : 'absence.failed' };
    }
    if (body.action === 'remove') {
      if (selected === id) selected = null;
      await load();
    }
    await loadStatus();
    if (logKey) loadNewerLog();
  }

  const nodes = $derived(Object.fromEntries((data?.config?.nodes || []).map((n) => [n.id, n])));
  // The devices in the order of the config. Ports without a number are filled in that order
  // (sockets.js, backend/layout.py), and an object lists keys of digits only ("20") first:
  // such a device would be drawn in another port than the backend counts it in.
  const nodeList = $derived(data?.config?.nodes || []);
  const refresh = $derived(data?.config?.refresh_seconds || 30);
  // #/settings/<kind>/<id>: open Settings at a given place (from the map):
  // device/<id> edit a device · add/<site> new device · find/<site> find devices
  // scan/<device> search the network of a DHCP server
  // site/<site> edit a location · newsite add a location
  // proposal/<id> load an AI change proposal as unsaved changes (the AI panel's "Open in Settings")
  // assistant the AI assistant tab (the AI panel's setup notice)
  // alerts the Alerts tab (the wizard's last step)
  // update the "New versions" section of the General tab (the badge next to the version)
  const intent = $derived.by(() => {
    const m = route.match(/^#\/settings\/(device|add|find|scan|clients|site|newsite|proposal|assistant|alerts|update)(?:\/(.+))?$/);
    return m ? { kind: m[1], id: m[2] ? decodeURIComponent(m[2]) : null } : null;
  });
  const settingsLink = (kind, id) => `#/settings/${kind}${id ? `/${encodeURIComponent(id)}` : ''}`;
  const time = $derived(lastUpdate ? lastUpdate.toLocaleTimeString(locale()) : '');

  // What to show. The setup wizard takes over while there is no config.
  const screen = $derived.by(() => {
    if (phase !== 'ready') return phase;
    if (route === '#/log' && data.state === 'ready' && can.log) return 'log'; // the change log as a page
    if (route === '#/devices' && data.state === 'ready') return 'devices'; // the device list: public like the map
    if (can.on) return data.state === 'ready' ? 'ready' : data.state; // the demo is always the map
    if (route === '#/log') return auth.password_set ? 'login' : data.state;
    if (needsHaPanel(auth) && (data.state === 'setup' || route === '#/settings' || intent)) return 'ha_panel';
    if (data.state === 'setup') return auth.password_set && !auth.logged_in ? 'login' : 'wizard';
    if (route === '#/settings' || intent) return auth.logged_in ? 'settings' : auth.password_set ? 'login' : 'create_password';
    if (route === '#/login') return auth.logged_in ? data.state : 'login';
    if (route.startsWith('#/summary') && !auth.logged_in && data.state === 'ready') return auth.password_set ? 'login' : data.state;
    return data.state; // ready | error
  });

  function go(hash) {
    if (location.hash !== hash) history.pushState(null, '', hash === '#/' ? location.pathname : hash);
    route = hash;
  }

  async function load() {
    try {
      const a = await api.auth();
      if (a.host_ok === false) { // opened under a name the server does not know (backend/hosts.py)
        auth = a;
        phase = 'host';
        return;
      }
      setDemo(!!demoFrom || !!a.demo);
      data = await api.config();
      auth = a;
    } catch {
      phase = 'api_error';
      return;
    }
    // the demo's language is not the user's: keep theirs (saved choice / browser)
    if (!demoFrom && !auth.demo) initLanguage(data.config?.language);
    phase = 'ready';
  }

  // the in-app demo: the user's own data stays untouched (the server serves the
  // demo from memory under /api/demo/*); "Leave demo" goes back where it started
  function enterDemo(from) {
    writeDemo(session, from);
    demoFrom = from;
    selected = null;
    logOpen = false;
    status = {};
    go('#/');
    load();
  }

  function leaveDemo() {
    const from = demoFrom;
    writeDemo(session, null);
    demoFrom = null;
    selected = null;
    left = null;
    logOpen = false;
    status = {};
    go(leaveRoute(from));
    load();
  }

  async function refreshAuth() {
    auth = await api.auth();
  }

  async function afterLogin() {
    await refreshAuth();
    if (route === '#/login') go('#/');
  }

  // next: where the wizard asks to go after saving ('alerts': the alert channels in Settings)
  async function afterSetup(next = null) {
    await load();
    go(next === 'alerts' ? '#/settings/alerts' : '#/');
  }

  async function loggedOut() {
    await refreshAuth();
    go('#/');
  }

  async function loadStatus() {
    try {
      status = await api.status();
      live = true;
      lastUpdate = new Date();
    } catch {
      live = false;
    }
  }

  // A newer LuNetka is out (backend/updates.py): the admin sees a badge next to the version
  // in the legend bar. Asked when the map opens and then once an hour; the server itself
  // checks once a day, this only reads what it saw.
  let update = $state(null);
  $effect(() => {
    if (screen !== 'ready' || !can.admin) { update = null; return; }
    const read = () => api.updateState().then((u) => (update = u)).catch(() => {});
    read();
    const timer = setInterval(read, 3600 * 1000);
    return () => clearInterval(timer);
  });

  // Logged-in users get a hint on the map when devices could join the Tailscale layer
  let tsPending = $state(0);
  $effect(() => {
    if (screen !== 'ready' || !can.admin) return;
    const list = data.config.nodes;
    api.tailscaleMatches().then((res) => {
      const ignored = new Set(JSON.parse(localStorage.getItem('lunetka.ignoredTailscaleMatches') || '[]'));
      tsPending = (res.matches || []).filter((m) => needsAction(m, list, ignored)).length;
    }).catch(() => (tsPending = 0));
  });

  const nameOf = (id) => nodes[id]?.name || id;

  // #/summary[/<id>] opens the weekly summary on the map; leaving the route closes it
  $effect(() => {
    const m = route.match(/^#\/summary(?:\/(.+))?$/);
    const ok = screen === 'ready' && can.review;
    untrack(() => {
      if (m && ok) {
        summaryPick = m[1] ? decodeURIComponent(m[1]) : null;
        left = 'summary';
      } else if (!m && left === 'summary') left = null;
    });
  });

  // #/?node=<id> (the device list's links, also a deep link): the map with that
  // device's detail open; the address goes back to #/ (the list stays one step back)
  $effect(() => {
    const id = linkedNode(route);
    if (!id || screen !== 'ready') return;
    untrack(() => {
      history.replaceState(null, '', location.pathname + location.search);
      route = '#/';
      if (nodes[id]) selectNode(id);
    });
  });
  // the device list replaces the map: a detail left open there would come back stale
  $effect(() => {
    if (screen === 'devices') untrack(() => (selected = null));
  });

  $effect(() => {
    if (screen === 'ready' && can.speedtest) whoami().then((w) => (me = w)).catch(() => (me = null));
    else me = null;
  });

  onMount(() => {
    load();
    const onpop = () => (route = location.hash || '#/');
    window.addEventListener('popstate', onpop);
    return () => window.removeEventListener('popstate', onpop);
  });

  // the change log follows the map (or its own page): a fresh first page whenever
  // it becomes available (login, entering or leaving the demo)
  const logKey = $derived(phase === 'ready' && (screen === 'ready' || screen === 'log') && can.log
    ? (can.on ? 'demo' : 'own') : null);
  $effect(() => {
    if (!logKey) {
      logEntries = [];
      logSeen = null;
      logOpen = false;
      return;
    }
    untrack(loadLog);
  });

  $effect(() => {
    if (screen !== 'ready' && screen !== 'log' && screen !== 'devices') return;
    let stopped = false;
    let timer;
    const expected = Object.keys(nodes).length;
    const cycle = async () => {
      await loadStatus();
      if (stopped) return;
      if (untrack(() => logKey && !logLoading)) loadNewerLog();
      // until the backend has finished its first check of every node, ask again soon
      const complete = live && Object.keys(status).length >= expected;
      timer = setTimeout(cycle, complete ? refresh * 1000 : 2000);
    };
    cycle();
    return () => {
      stopped = true;
      clearTimeout(timer);
    };
  });
</script>

<svelte:window onpointermove={onpeekmove} />

<Header title={data?.config?.title || ''} polling={screen === 'ready' || screen === 'log' || screen === 'devices'} {live} {time}
  actions={headerActions} />

{#if screen === 'loading'}
  <p class="center muted">{t('app.loading')}</p>
{:else if screen === 'api_error'}
  <div class="center">
    <p>{t('app.api_error')}</p>
    <button class="btn" type="button" onclick={load}>{t('app.retry')}</button>
  </div>
{:else if screen === 'host'}
  <div class="center ha-panel">
    <h2>{t('host.title')}</h2>
    <p>{t('host.lead', { host: auth.host })}</p>
    <p>{t(auth.password_set ? 'host.login' : 'host.setup')}</p>
    <p class="muted">{t('host.variable')}</p>
  </div>
  {#if auth.password_set}
    <Login min={auth.min_password} install={auth.install} ondone={load} oncancel={null} />
  {/if}
{:else if screen === 'wizard'}
  <Wizard {auth} ondone={afterSetup} ondemo={() => enterDemo('wizard')} />
{:else if screen === 'login'}
  <Login min={auth.min_password} install={auth.install} ondone={afterLogin} oncancel={data.state === 'setup' ? null : () => go('#/')} />
{:else if screen === 'ha_panel'}
  <div class="center ha-panel">
    <h2>{t('login.ha_panel_title')}</h2>
    <p>{t('login.ha_panel')}</p>
  </div>
{:else if screen === 'create_password'}
  <Login mode="create" min={auth.min_password} install={auth.install} ondone={refreshAuth} oncancel={() => go('#/')} />
{:else if screen === 'settings'}
  {#key route}
    <Settings {intent} {prefill} onprefilled={() => (prefill = null)} onsaved={load} onclose={() => go('#/')} onloggedout={loggedOut}
      ondemo={() => enterDemo('settings')} />
  {/key}
{:else if screen === 'error'}
  <ConfigErrors issues={data.issues} />
{:else if screen === 'devices'}
  <Devices nodes={data.config.nodes || []} sites={data.config.sites || []} {status} onclose={() => go('#/')} />
{:else if screen === 'log'}
  <ChangeLog mode="page" entries={logEntries} more={logMore} loading={logLoading} error={logError} unread={logUnread}
    seenBefore={logSeenBefore} sites={data.config.sites || []} {nameOf} exists={(id) => !!nodes[id]}
    onselect={selectFromLog} onmarkread={markLogRead} onloadmore={loadOlderLog} onretry={loadLog}
    repeats={logRepeats} onsummary={(id) => { markLogRead(); openSummary(id); }}
    onclients={can.settings ? () => { markLogRead(); go(settingsLink('clients')); } : null}
    {status} onaddress={can.admin ? answerAddress : null} onabsence={can.admin ? answerAbsence : null}
    onclose={() => { markLogRead(); go('#/'); }} />
{:else}
  {#if can.on}
    <div class="demobar" role="status">
      <span>{t(can.leave ? 'demo.banner' : 'demo.banner_server')}</span>
      {#if can.leave}<button class="hbtn" type="button" onclick={leaveDemo}>{t('demo.leave')}</button>{/if}
    </div>
  {/if}
  {#if can.admin && tsPending}
    <div class="tsbar">{t('map.ts_matches', { count: tsPending })}
      <button class="hbtn" type="button" onclick={() => go('#/settings')}>{t('map.ts_review')}</button></div>
  {/if}
  {#if speedOpen && can.speedtest}
    <!-- a window over the map (a click beside it or Esc closes it), not a block that pushes the map down -->
    <div class="stback" role="presentation" onpointerdown={(e) => { if (e.target === e.currentTarget) speedOpen = false; }}>
      <div class="stpanel" role="dialog" aria-modal="true" aria-labelledby="st-title" tabindex="-1" bind:this={stPanel}>
        <button class="close" type="button" onclick={() => (speedOpen = false)} aria-label={t('drawer.close')}>×</button>
        <h3 id="st-title">{t('speedtest.title')}</h3>
        <p class="who">{#if me?.panel}{t('speedtest.panel')}
            {#if me.direct_port}<a href={directUrl(me.direct_port)} target="_blank" rel="noopener">{t('speedtest.panel_open')}</a>{/if}
          {:else}{me?.local ? t('speedtest.local') : me?.node ? t('speedtest.this_device', { name: nameOf(me.node) })
            : t('speedtest.no_node')}{/if}</p>
        <SpeedTest {nameOf} ondone={loadStatus} />
      </div>
    </div>
  {/if}
  <Legend {refresh} version={auth?.version} newer={update?.newer ? update.latest : ''}
    pangolin={nodeList.some((n) => n.type === 'pangolin')} />
  {#if aiMode && hover && left === null}
    <!-- the strip at the left edge that lets the chat peek out (lib/peek.js) -->
    <div class="peekedge" aria-hidden="true"
      onpointerenter={() => peekLater('edge', PEEK_OPEN_MS)} onpointerleave={() => clearTimeout(peekTimer)}></div>
  {/if}
  <!-- a click into the map closes a peeked chat; a pan-drag or zoom does not
       (the user may be looking for what the chat talks about) -->
  <TopologyMap view={data.view} {nodes} list={nodeList} {status} onselect={selectNode}
    onmapclick={() => aiPeek && peekEvent('map')}
    canEdit={can.admin} onsite={(kind, id) => go(settingsLink(kind, id))}
    onwire={can.admin ? wire : null}
    onwidth={(id, w) => api.siteWidth(id, w).then(load).catch(() => {})} />
  <Drawer node={selected ? nodes[selected] : null} status={selected ? status[selected] : null}
    onclose={() => { selected = null; closeLog(); }}
    onback={logOpen ? () => (selected = null) : null} backLabel={t('log.title')}
    ports={selected ? portPlan(nodes[selected], nodeList, data.config.links) : null}
    socket={selected ? socketOf(portPlan(nodes[nodes[selected]?.parent], nodeList), selected) : null}
    mesh={selected ? meshRoles(nodeList)[selected] || null : null}
    parent={selected ? nodes[nodes[selected]?.parent] : null} mine={!!selected && !can.on && me?.node === selected && !me?.local}
    {nameOf} ondone={loadStatus}
    canEdit={can.admin} onedit={can.settings ? (id) => { selected = null; go(settingsLink('device', id)); } : null}
    onfind={can.settings && can.admin ? (id) => { selected = null; go(settingsLink('scan', id)); } : null}
    onmonitor={(id, monitor) => { prefill = monitor; selected = null; go(settingsLink('device', id)); }}
    onask={canAsk ? openAssistant : null} onrename={can.admin ? renameNode : null}
    outages={can.review} onexplainoutages={canAsk ? explainOutages : null}
    onaddress={can.admin ? answerAddress : null} onabsence={can.admin ? answerAbsence : null} />
  {#if can.log}
    <ChangeLog open={logOpen && !selected} entries={logEntries} more={logMore} loading={logLoading} error={logError}
      unread={logUnread} seenBefore={logSeenBefore} sites={data.config.sites || []} {nameOf} exists={(id) => !!nodes[id]}
      onselect={selectFromLog} onmarkread={markLogRead} onloadmore={loadOlderLog} onretry={loadLog} onclose={closeLog}
      {status} onaddress={can.admin ? answerAddress : null} onabsence={can.admin ? answerAbsence : null}
      repeats={logRepeats} onsummary={(id) => { closeLog(); openSummary(id); }}
      onclients={can.settings ? () => { closeLog(); go(settingsLink('clients')); } : null}
      onpage={() => { markLogRead(); logOpen = false; logSeenBefore = logSeen; go('#/log'); }} />
  {/if}
  {#if can.review}
    <ReviewPanel open={reviewOpen} {nameOf} siteName={(id) => data.config.sites?.find((s) => s.id === id)?.name || id}
      drawerOpen={!!selected} onselect={selectNode} onexplain={canAsk ? explainReview : null} onclose={closeLeft} />
  {/if}
  {#if can.review}
    <SummaryPanel open={summaryOpen} pick={summaryPick} demo={can.on} {nameOf}
      siteName={(id) => data.config.sites?.find((s) => s.id === id)?.name || id}
      drawerOpen={!!selected} onselect={selectNode} onexplain={canAsk ? () => explainOutages(null) : null}
      onsetup={can.settings && can.admin ? () => { closeLeft(); go(settingsLink('assistant')); } : null}
      onclose={closeLeft} />
  {/if}
  {#if aiMode}
    <AssistantPanel open={aiOpen} node={aiNode ? nodes[aiNode] : null} {nameOf} drawerOpen={!!selected} prompt={aiPrompt}
      onclose={closeLeft}
      oninteract={() => aiPeek === 'peek' && peekEvent('interact')} onclearnode={() => { aiNode = null; aiBack = null; }}
      onback={aiBack ? () => { selected = aiBack; closeLeft(); }
        : aiFromReview ? () => { aiFromReview = false; left = 'review'; } : null}
      backLabel={aiBack ? nodes[aiBack]?.name || '' : aiFromReview ? t('review.title') : ''}
      onproposal={can.settings && can.admin ? (id) => { closeLeft(); go(settingsLink('proposal', id)); } : null}
      setup={aiMode === 'chat' ? null : aiMode}
      onsetup={() => { closeLeft(); go(settingsLink('assistant')); }}
      onlogin={() => { closeLeft(); go('#/login'); }} />
  {/if}
{/if}

<style>
  .center { text-align: center; margin: 64px auto; }
  .ha-panel { max-width: 560px; padding: 0 16px; }
  .muted { color: var(--muted); }
  .hbtn {
    background: var(--panel2); color: var(--text); border: 1px solid var(--line); border-radius: 8px;
    padding: 4px 10px; font: inherit; font-size: 12.5px; cursor: pointer; white-space: nowrap;
  }
  .hbtn:hover { border-color: var(--accent); }
  /* lets the AI chat peek out: a thin strip at the left edge, under the panel (z 50) */
  .peekedge { position: fixed; left: 0; top: 0; bottom: 0; width: 8px; z-index: 40; }
  .peekedge:hover { background: linear-gradient(to right, color-mix(in srgb, var(--accent) 35%, transparent), transparent); }
  .stback {
    position: fixed; inset: 0; z-index: 55; display: flex; align-items: flex-start; justify-content: center;
    padding: 14vh 16px 16px; background: rgba(0, 0, 0, 0.5); overflow: auto;
  }
  .stpanel {
    position: relative; padding: 20px 22px; width: min(440px, 100%); background: var(--panel2);
    border: 1px solid var(--line); border-radius: 14px; box-shadow: 0 18px 60px rgba(0, 0, 0, 0.55);
  }
  .stpanel:focus { outline: none; }
  .stpanel h3 { font-size: 15px; margin: 0 28px 6px 0; }
  .stpanel .who { color: var(--muted); font-size: 12px; margin: 0 0 10px; }
  .stpanel .close { position: absolute; top: 10px; right: 12px; border: 0; background: none; color: var(--muted); font-size: 20px; cursor: pointer; }
  .demobar {
    display: flex; align-items: center; gap: 10px; flex-wrap: wrap; padding: 8px 28px; font-size: 12.5px;
    color: var(--amber); background: rgba(210, 153, 34, 0.08); border-bottom: 1px solid rgba(210, 153, 34, 0.4);
  }
  .tsbar {
    display: flex; align-items: center; gap: 10px; flex-wrap: wrap; padding: 8px 28px; font-size: 12.5px;
    color: var(--ts); background: rgba(179, 107, 255, 0.06); border-bottom: 1px solid rgba(179, 107, 255, 0.25);
  }
</style>
