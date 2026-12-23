// `varic://` deep links — parsing ONLY. Electron-free, so it is unit-testable, and
// deliberately the whole security boundary for the scheme.
//
// THE THREAT, stated plainly: once a scheme is registered, ANY web page can navigate the
// user's browser to `varic://<whatever>` and this process will be handed the string. So
// this module treats every input as hostile and answers with a destination it CONSTRUCTED,
// never one the URL supplied. That is why there is no "path" parameter anywhere below —
// a link that could name its own in-app path would let a hostile page drive the packaged
// app to any route, including ones that act on a project.
//
// The vocabulary is deliberately the SAME query the extension already builds for the web
// app (`sessions.linkFor`): project_id / tab / run, plus section / origin. One
// spelling across the extension, the web interstitial and this parser means there is no
// translation table to drift.
//
// THE ONE EXCEPTION: `connect` DOES carry a host — on purpose, it is the verb's whole job.
// `varic://connect?server=https://varic.acme.com` is a self-hosted server's "Open in Varic
// app". It never navigates anything: the value is handed, unjudged, to lib/server.js
// `connectTo`, whose validOrigin is the boundary and whose NATIVE confirm (Cancel the default)
// is the only way it takes effect — no page can draw or click that dialog. It is read BEFORE
// the sign-in gate (a signed-out app must accept it) and needs no window to wait for.
//
// AND `github` CARRIES GITHUB'S ANSWER: what github.com sent the browser after Connect GitHub,
// from the server's /github/app page. It navigates nothing either: lib/githubfinish.js posts it
// to this app's own server on the session the app holds, and the server completes it only for the
// account that started it. Four keys, each held to its shape; none of them is ever logged.

// The registered URL scheme, and the verbs it accepts: `varic://open?...`,
// `varic://connect?server=...` and `varic://github?...`, each with its OWN allowlist — another
// verb is added here on purpose, never inherited. The scheme is the LANE's (lib/environments.js `identityFor`:
// `varic`, or `varic-uat` for Varic UAT, which installs beside Varic): main.js passes it in,
// and electron-builder's `protocols` come from the same row. `varic` is a source run's.
const SCHEME = 'varic';
const VERB = 'open';
const CONNECT = 'connect';
const GITHUB = 'github';

// The site the extension was on when it asked. A bare scheme + lowercase DNS-shaped host
// (labels of 1–63 [a-z0-9-], no leading/trailing hyphen, no empty label) + an optional REAL
// port (1..65535), at most 200 chars — because the app only ever MATCHES it against a
// project's site origins, so a value with a path, userinfo or query is not an origin and is
// dropped rather than trimmed.
//
// apps/frontend/src/utils/openInApp.ts `displayableOrigin` applies the IDENTICAL rule to
// decide what /open may PRINT. Two languages, so the tests on both sides are the link:
// test/deeplink.test.js here, apps/frontend/test/open_in_app.test.mjs there.
const ORIGIN =
  /^https?:\/\/[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*(?::(\d{1,5}))?$/;

function isOrigin(v) {
  if (v.length > 200) return false;
  const m = ORIGIN.exec(v);
  if (!m) return false;
  if (m[1] === undefined) return true;
  const port = Number(m[1]);
  return port >= 1 && port <= 65535;
}

// Every query key the app will act on, with a validator each. A key that is not here is
// DROPPED silently: the destination is still built, just without the part we do not trust.
const PARAMS = {
  project_id: (v) => /^\d{1,12}$/.test(v),
  // The tab names the SPA routes to. An allowlist rather than a pattern, because this is
  // the one field that chooses what the app DISPLAYS on arrival. Every entry here is a screen
  // that only DISPLAYS on arrival — none of them acts on a project by being routed to.
  tab: (v) => ['workflows', 'chat', 'settings', 'changes', 'integrations', 'agents'].includes(v),
  run: (v) => /^[A-Za-z0-9_-]{1,64}$/.test(v),
  // An agent and one of its runs: the Agents tab opens that agent's chat at the run.
  agent: (v) => /^[1-9]\d{0,11}$/.test(v),
  turn: (v) => /^[1-9]\d{0,11}$/.test(v),
  section: (v) => /^[a-z][a-z0-9-]{0,40}$/.test(v),
  origin: isOrigin,
};

// What GitHub puts on its redirect. `state` is the server's signed token, and is required.
const GITHUB_PARAMS = {
  state: (v) => /^[A-Za-z0-9_:.=-]{20,2000}$/.test(v),
  code: (v) => /^[A-Za-z0-9_-]{1,200}$/.test(v),
  installation_id: (v) => /^\d{1,20}$/.test(v),
  setup_action: (v) => ['install', 'update', 'request'].includes(v),
};

// The tabs above that the WORKSPACE has: with no project named they open the workspace shell.
const WORKSPACE_TABS = ['chat', 'integrations', 'agents'];

/** The parsed `<scheme>:` url when its verb is `verb`, else null. */
function linkFor(raw, verb, scheme) {
  if (typeof raw !== 'string' || raw === '') return null;
  let url;
  try {
    url = new URL(raw);
  } catch {
    return null; // not a URL at all — the OS hands us the argv verbatim
  }
  if (url.protocol !== `${scheme}:`) return null;
  // The verb slot holds the verb and nothing else: no `user@`, no `:port`.
  if (url.username || url.password || url.port) return null;
  // `varic://open?x=1` parses with host 'open' and empty path; `varic:open?x=1` parses with
  // pathname 'open' and empty host. Both spellings reach us from different OSes, so accept
  // the verb from either slot and require it to be the only thing there. Any case: a scheme
  // url's host is case-blind, and this one is not lowercased for us (`varic:` is not special).
  const host = url.hostname.toLowerCase();
  const named = (host || url.pathname.replace(/^\/+/, '').replace(/\/+$/, '')).toLowerCase();
  if (named !== verb) return null;
  if (host === verb && url.pathname.replace(/\/+/g, '') !== '') return null;
  return url;
}

/** The server a `varic://connect` link names, as it came: a string ('' when it names none, or
 *  names more than one), or null when the link is not a connect link. Every other key is
 *  ignored. The string is NOT judged here — lib/server.js refuses what it cannot use, aloud. */
function parseConnect(raw, scheme = SCHEME) {
  const url = linkFor(raw, CONNECT, scheme);
  if (!url) return null;
  const named = url.searchParams.getAll('server');
  return named.length === 1 ? named[0] : '';
}

/** The server's workspace a connect link asks to land on (`workspace=<id>`), or null. The app
 *  opens it only if the account signed in there is a member (lib/workspaces.js `land`). */
function connectWorkspace(raw, scheme = SCHEME) {
  const url = linkFor(raw, CONNECT, scheme);
  const named = url ? url.searchParams.getAll('workspace') : [];
  return named.length === 1 && /^[1-9]\d{0,11}$/.test(named[0]) ? Number(named[0]) : null;
}

/** GitHub's answer in a `varic://github` link, or null when it is not one or any key is not in
 *  its exact shape: half an answer cannot finish a connection, so nothing is dropped quietly. */
function parseGithub(raw, scheme = SCHEME) {
  const url = linkFor(raw, GITHUB, scheme);
  if (!url) return null;
  const out = {};
  for (const [key, check] of Object.entries(GITHUB_PARAMS)) {
    const named = url.searchParams.getAll(key);
    if (named.length === 0) continue;
    if (named.length > 1 || !check(named[0])) return null;
    out[key] = named[0];
  }
  return out.state ? out : null;
}

/**
 * The in-app destination for a `varic://` url, or null if there is nothing safe to do.
 *
 * Returns a PATH + SEARCH string ('/devtools?project_id=3&tab=workflows'), never an origin:
 * the caller joins it to the loaded page's own origin, so a link can never redirect the app
 * at another host.
 */
function parseDeepLink(raw, scheme = SCHEME) {
  const url = linkFor(raw, VERB, scheme);
  if (!url) return null;
  const out = new URLSearchParams();
  for (const [key, check] of Object.entries(PARAMS)) {
    const value = url.searchParams.get(key);
    if (typeof value === 'string' && check(value)) out.set(key, value);
  }
  // No project named but a tab asked for: a WORKSPACE tab is the workspace shell's own page
  // (`/devtools`, no project open); anything else is a project's, so it lands on the project
  // list, which carries the surviving keys through the pick. A bare `varic://open` with nothing
  // usable still means "bring the app up" — the window is surfaced by the caller and we land on
  // the app's own home (`/`, the workspace landing) rather than a stale route.
  if (!out.has('project_id')) {
    if (!out.has('tab')) return '/';
    const workspace = WORKSPACE_TABS.includes(out.get('tab')) && !out.has('origin');
    return `${workspace ? '/devtools' : '/devtools/projects'}?${out.toString()}`;
  }
  return `/devtools?${out.toString()}`;
}

/**
 * The deep link inside a process argv, or null.
 *
 * Windows and Linux deliver the url as an ARGUMENT (to a cold start, or to the running
 * instance via second-instance) rather than through an event, and it is not always last:
 * Chromium appends its own switches. So scan for the scheme instead of indexing.
 */
function deepLinkFromArgv(argv, scheme = SCHEME) {
  if (!Array.isArray(argv)) return null;
  return argv.find((a) => typeof a === 'string' && a.toLowerCase().startsWith(`${scheme}://`)) || null;
}

/**
 * Register the scheme and wire every route the OS can deliver one down. Returns
 * `{ isPrimary, route, drain }` — main.js keeps the three top-level STATEMENTS (this call,
 * the ready guard, the did-finish-load drain) and none of the bodies, per that file's rule.
 *
 * Electron is INJECTED (`app`), like every other module under lib/, so this stays testable
 * under a plain `node --test` with a fake.
 *
 * `navigate(dest)` must return false when there is no page yet — that is the signal to park
 * the link rather than drop it, and it is the whole reason a cold start works at all.
 */
function installDeepLinks({ app, navigate, showWindow, connect = () => {}, github = () => {}, argv = [], execPath = '', defaultApp = false, resolve = (p) => p, scheme = SCHEME }) {
  let pending = null;
  let held = null; // a connect or github link that came before `ready`, as the call to make then

  // In DEV the executable is electron itself, so the OS must be given the argv that
  // re-launches THIS project — registering bare execPath would hand every varic:// link
  // to a stray electron binary with no app.
  if (defaultApp) {
    if (argv.length >= 2) app.setAsDefaultProtocolClient(scheme, execPath, [resolve(argv[1])]);
  } else {
    app.setAsDefaultProtocolClient(scheme);
  }

  const whenReady = (call) => { if (app.isReady()) call(); else held = call; };
  // A github link brings the window forward itself, once there is something to see: a first
  // connect goes on to GitHub's install page, and the app jumping in front of it would hide it.
  const surface = (raw) => { if (!parseGithub(raw, scheme)) showWindow(); };

  // `connect` first, and never through `navigate`: that waits for the sign-in, this must not.
  function route(raw) {
    const server = parseConnect(raw, scheme);
    if (server !== null) {
      const workspace = connectWorkspace(raw, scheme);
      whenReady(() => connect(server, workspace));
      return;
    }
    const answer = parseGithub(raw, scheme);
    if (answer) return void whenReady(() => github(answer));
    const dest = parseDeepLink(raw, scheme);
    if (!dest) return; // not ours, or nothing safe to do — dropped, never guessed at
    if (!navigate(dest)) pending = dest;
  }

  // A deep link must reach the RUNNING app, never boot a second copy: two instances would
  // contend on one SQLite WAL and supervise two sets of runner children. On Windows and
  // Linux the OS launches a new process and hands it the url in argv, so the lock is what
  // turns that launch into a message to the instance already up.
  const isPrimary = app.requestSingleInstanceLock();
  if (isPrimary) {
    app.on('second-instance', (_event, nextArgv) => {
      const link = deepLinkFromArgv(nextArgv, scheme);
      surface(link);
      route(link);
    });
    // Cold start on Windows/Linux: the url is in OUR OWN argv, and there is no event for it.
    // Parked either way: nothing can be navigated or asked before `ready`.
    const first = deepLinkFromArgv(argv, scheme);
    const server = parseConnect(first, scheme);
    const answer = parseGithub(first, scheme);
    if (server !== null) held = () => connect(server, connectWorkspace(first, scheme));
    else if (answer) held = () => github(answer);
    pending = parseDeepLink(first, scheme);
  }

  // macOS route — an event, never argv, and it fires on both cold start and while running.
  // Registered before `ready`, because a cold start's url is delivered before it and is
  // simply lost if nothing is listening yet.
  app.on('open-url', (event, url) => {
    event.preventDefault();
    // Before `ready` there is no window to surface and BrowserWindow would throw; the
    // parked link is delivered by the caller's did-finish-load instead.
    if (app.isReady()) surface(url);
    route(url);
  });

  return {
    isPrimary,
    route,
    // Once `ready` and the window are up: the connect or github link that came before them.
    ready() {
      const call = held;
      held = null;
      if (call) call();
    },
    // A switch of server was confirmed: no link meant for this one is delivered.
    dropHeld() {
      pending = null;
      held = null;
    },
    // Deliver a parked link. Emptying the slot BEFORE navigating is what stops the
    // navigation's own did-finish-load from looping straight back in here.
    drain() {
      if (!pending) return false;
      const dest = pending;
      pending = null;
      // A page of the app's own finishes loading too (the starting page, a data: URL), before
      // there is anywhere to navigate: the link stays parked for the load that follows.
      if (navigate(dest)) return true;
      pending = dest;
      return false;
    },
  };
}

module.exports = { parseDeepLink, parseConnect, parseGithub, connectWorkspace, deepLinkFromArgv, installDeepLinks, isOrigin, VERB, CONNECT, PARAMS };
