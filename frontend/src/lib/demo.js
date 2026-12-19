// Demo mode in the browser: the fictional network of backend/demo.
//
// Two ways in:
// - in the app ("View demo" in the wizard or Settings → General): the browser
//   switches its map requests to /api/demo/*, which the server computes in
//   memory; the user's own config, history and secrets are never touched. The
//   choice lives in sessionStorage (this tab only), with where to go back to;
// - a server started with LUNETKA_DEMO=1 (`auth.demo`): every request is the
//   demo already and there is nothing to leave.
// Pure functions, tested with `npm test`.

export const DEMO_KEY = 'lunetka.demo';
const ORIGINS = ['wizard', 'settings', 'map'];

/** The path a map request takes in demo mode ('/api/config' → '/api/demo/config').
 *  The review, the change log, repeated outages and the weekly summary are admin
 *  endpoints normally; in the demo they are public. */
export function demoPath(path, on) {
  if (!on) return path;
  if (path.startsWith('/api/admin/review')) return '/api/demo/review';
  if (path.startsWith('/api/admin/changes')) return path.replace('/api/admin/changes', '/api/demo/changes');
  if (path.startsWith('/api/admin/outages')) return path.replace('/api/admin/outages', '/api/demo/outages');
  if (path.startsWith('/api/admin/summaries')) return path.replace('/api/admin/summaries', '/api/demo/summaries');
  return path.replace(/^\/api\/(config|status|history)\b/, '/api/demo/$1');
}

/** Where the in-app demo was opened from ('wizard' | 'settings' | 'map'), or null. */
export function readDemo(storage) {
  try {
    const v = storage?.getItem(DEMO_KEY);
    return ORIGINS.includes(v) ? v : null;
  } catch {
    return null;
  }
}

/** Remember (or with null forget) that this tab shows the demo. */
export function writeDemo(storage, from) {
  try {
    if (from && ORIGINS.includes(from)) storage?.setItem(DEMO_KEY, from);
    else storage?.removeItem(DEMO_KEY);
  } catch {
    /* private mode: the demo still works until a reload */
  }
}

/** The route "Leave demo" goes back to. */
export function leaveRoute(from) {
  return from === 'settings' ? '#/settings' : '#/';
}

/** What the map offers in demo mode. `local`: the in-app demo (a real server
 *  behind it); `server`: a LUNETKA_DEMO server. Nothing that changes, measures or
 *  logs in is offered; the review and the change log are (fictional data); the AI only on a demo
 *  server with a key (its tools then see demo data only). */
/** What the AI button and panel show: 'chat' (ready to use), 'setup' (the assistant
 *  is off or has no key: how to turn it on), 'login' (on, but only for the admin),
 *  null (hidden: a demo without the assistant has no Settings to point to).
 *  `can` is demoFeatures(); `auth` is /api/auth. */
export function aiPanel(can, auth) {
  if (can?.ai) return 'chat';
  if (can?.on) return null;
  return auth?.assistant ? 'login' : 'setup';
}

export function demoFeatures({ local = false, server = false, auth = null } = {}) {
  const on = !!(local || server);
  if (!on) {
    const admin = !!auth?.logged_in;
    return { on, admin, review: admin, log: admin, ai: admin && !!auth?.assistant, speedtest: true, settings: true, leave: false };
  }
  return { on, admin: false, review: true, log: true, ai: !local && !!auth?.assistant, speedtest: false, settings: false, leave: !!local };
}
