// Cloud projects INSIDE the main window. The page lists them beside the projects on this
// computer (`cloudProjects`), and opening one shows the hosted server's OWN web UI in a view
// laid over the window's content (`openCloud`). No second window.
//
// That view is a REMOTE SITE running inside the app and is treated as one:
//
//   - its own persistent cookie jar (PARTITION): the hosted sign-in survives a relaunch and
//     never meets the local backend's session, which lives in the default one;
//   - sandboxed, context-isolated, and its preload is cloud-preload.js, NOT preload.js: one
//     inert boolean and nothing else. No `window.varic`, no ipcRenderer, so it has no channel
//     into this process — and the two channels below answer the main window's page only;
//   - it may only be AT the hosted origin (`decide`). Anything else leaves for the system
//     browser through lib/externalurl.js (https only) or is dropped;
//   - it opens no window of its own;
//   - the microphone and copy-to-clipboard for the hosted origin, no other permission.
//
// What the local page gets from the hosted server is the JSON of its project list and
// nothing else: the request is made HERE, with the partition's cookies, and no cookie or
// token is returned. What it can ask the view to show is a PATH on the hosted origin
// (`cloudPath`), never an address. What it can CHANGE there is lib/cloudwrite.js's two actions.
//
// THE HOSTED PROJECT LIST IS NEVER SHOWN. The app has one list, the local page's. When the
// view reaches the hosted list (its "Projects" link, the end of a sign-in) the view is taken
// away and the local page is told (`CHANGED`). A full navigation there is stopped before it
// starts; one the hosted page makes with history.pushState cannot be stopped, only answered.
//
// Hosted sign-in is an email and a password posted to the same origin
// (services/backend/devtools/api/auth.py) — no OAuth redirect — so the lock needs no exception.
//
// HOW IT LOOKS (hidden until rendered, see-through, the local theme): lib/cloudview-paint.js.
//
// ONE VIEW PER WINDOW, KEPT, on its window from its build and never moved: a view put on a
// window after its page ran never draws again (measured on Electron 33, macOS, still applied:
// Skills, Projects, Skills left a blank window). Taken away it is hidden, its page running; the next hosted page is
// routed there in place (`inPlace`) and shown once rendered. A new view boots the hosted app
// from nothing (measured 2–4 s blank on every Skills open); signed in, it is warmed first.
// The see-through create wizard alone gets a view of its own: one that has shown an opaque
// page keeps that colour behind a see-through one (measured on Electron 33, macOS; still applied).
//
// SIGN IN FIRST (lib/cloudgate.js holds the rule). Until the hosted server says this profile
// is signed in, the view IS the app: the hosted /login over the whole window, the local page
// not loaded behind it, and nothing the local page or a deep link asks for is done. The view
// cannot admit anyone — every page it reaches is followed by the shell asking the server.
//
// GITHUB CONNECT is no exception. The consent screen the hosted page opens with window.open
// leaves for the system browser like every other https url; the hosted callback signs that
// browser in and resumes there, and the hosted page's own poll reads the grant.
//
// Electron-free like the rest of lib/: `WebContentsView`, `session` and `shell` arrive on ctx.
const path = require('path');

const cloudgate = require('./cloudgate');
const cloudread = require('./cloudread');
const paint = require('./cloudview-paint');
const routes = require('./cloudroutes');
const { openExternalUrl } = require('./externalurl');
const { applyTitleBarChrome } = require('./webui');
const { pageUrl } = require('./backend/page');
const { fromAppPage } = require('./sender');

const PARTITION = 'persist:varic-cloud';
const { parse, hostedOrigin, cloudPath, localFor, isListRoute, withoutTwin, cloudDestination, decide, allowPermission, LIST_PATH, NOT_HTTPS } = routes;
const CHANNELS = { projects: cloudread.CHANNELS.projects, read: cloudread.CHANNELS.read, open: 'open-cloud', account: cloudread.CHANNELS.account, signOut: 'cloud-sign-out' };
const CHANGED = 'cloud-changed';
const LOGIN_PATH = '/login';
const SIGN_IN_FIRST = 'Sign in to Varic first.';
// What the kept view is warmed with, once signed in and the local page has had its start.
const WARM_PATH = '/devtools?tab=skills';
const WARM_DELAY_MS = 1000;
// The kept view's page sent to `dest` through its own router, answering once the route has
// drawn: its DOM changed and then went quiet (or 800 ms). Already there, at once.
const routeTo = (dest) => `(() => { const dest = ${JSON.stringify(dest)}; if (location.pathname + location.search + location.hash === dest) return true;`
  + ` history.pushState(null, '', ${JSON.stringify(dest)}); dispatchEvent(new PopStateEvent('popstate'));`
  + " return new Promise((done) => { const root = document.getElementById('root'); let quiet = 0;"
  + ' const end = () => { seen.disconnect(); clearTimeout(quiet); done(true); };'
  + ' const seen = new MutationObserver(() => { clearTimeout(quiet); quiet = setTimeout(end, 40); });'
  + ' if (root) seen.observe(root, { childList: true, subtree: true, characterData: true }); setTimeout(end, 800); }); })()';
const NO_STRIP = { place: () => {}, height: () => 0 };
const isWizard = (url) => { const at = parse(url); return !!at && at.pathname === LIST_PATH && at.searchParams.get('new') === '1'; };
const lookOf = (url) => { const at = parse(url); return at ? Object.keys(paint.LOOK_KEYS).map((k) => at.searchParams.get(k)).join('|') : ''; };

/** lib/cloudview-paint.js's failure page, held to the hosted origin. */
function errorPageUrl(origin, failedUrl, { gate = false, dark = false, vp = null } = {}) {
  return paint.errorPageUrl(origin, failedUrl, { gate, dark, vp, listPath: LIST_PATH, retryOk: (url) => decide(origin, url) === 'allow' });
}

/**
 * Register the four channels and return `{ enter, admitted, open, route, dismiss, contents }`.
 * `enter()` is what a window calls instead of loading the local page: the gate decides.
 * `showLocal()` loads the local page and `showSentence(text)` puts one sentence in its place;
 * both are main.js's, because the local server's start is. `route(dest)` is the deep-link
 * hook: true when the cloud view took the link, false to let the main page have it — or park
 * it, when there is no window yet. `contents()` is the view's webContents while it is showing
 * (what the app menu should act on), else null. `onChange()` runs wherever the sign-in or the
 * view changed (lib/teampass.js refreshes on it); `beforeSignOut()` while the cookie still works.
 * `onGate(up)` runs as the gate goes up (true) and comes down (false). `strip` is the update
 * notice docked under a signed-in view (lib/updatestrip.js): placed while one is up, its room kept.
 */
function install(ctx, ipcMain, { showLocal, showSentence, onChange = () => {}, beforeSignOut = async () => {}, onGate = () => {}, strip = NO_STRIP }) {
  const origin = hostedOrigin(ctx.apiUrl);
  // The addresses the shell opens itself carry the local page's look, as the page's own do.
  const login = () => paint.withLook(ctx, `${origin}${LOGIN_PATH}`);
  const blank = () => pageUrl('', { dark: paint.isDark(ctx), palette: paint.palette(ctx) });
  const failed = (url) => errorPageUrl(origin, url, { gate: !admitted, dark: paint.isDark(ctx, false), vp: paint.palette(ctx) });
  const server = cloudgate.hosted(() => ctx.session.fromPartition(PARTITION), origin);
  let view = null; // kept until its window closes (see the top of this file)
  let home = null; // the window it was built for
  let placed = null; // the window it is on, from its build until it ends
  let doc = null; // what its page is ({ look, wizard, ok, done }): may a route be sent there?
  let host = null; // the window the view is attached to: it is up
  let shown = false; // …and it is on screen: it is attached hidden until its page has rendered
  let turn = 0; // the newest page asked of the view; an older one's reveal is dropped
  let sessionReady = false;
  let admitted = false; // the hosted server said this profile is signed in (or the offline rule did)
  let asked = 0; // the newest question put to the server; an older answer is dropped
  let remembered = null;
  const handsBack = (url) => isListRoute(origin, url, !admitted);

  const webPreferences = {
    partition: PARTITION,
    contextIsolation: true,
    sandbox: true,
    nodeIntegration: false,
    webviewTag: false,
    // The kept view is routed and rendered while hidden: a throttled one answers a second late.
    backgroundThrottling: false,
    // Beside this file, so `lib/**` packages it with no build-config entry of its own.
    preload: path.join(__dirname, 'cloud-preload.js'),
  };

  const leave = (url) => {
    if (decide(origin, url) === 'external') openExternalUrl(url, ctx.shell.openExternal).catch(() => {});
  };
  // Hold the view to the hosted origin; the rest leaves for the browser or is dropped.
  // `before(url)` answering true means the navigation was taken care of and must not happen.
  function hold(wc, before) {
    const lock = (event, url) => {
      if (before(url)) return void event.preventDefault();
      if (decide(origin, url) === 'allow') return;
      event.preventDefault();
      leave(url);
    };
    wc.on('will-navigate', lock);
    // Frames redirect as they do in a browser; only the view's own page is held.
    wc.on('will-redirect', (event, url, _inPlace, isMainFrame) => { if (isMainFrame !== false) lock(event, url); });
  }
  const refuse = ({ url }) => { leave(url); return { action: 'deny' }; };

  // Once per run: the partition's session outlives every view built on it.
  function secure(session) {
    sessionReady = true;
    session.setPermissionRequestHandler((_wc, permission, callback, details = {}) =>
      callback(allowPermission(origin, permission, details.requestingUrl, details.mediaTypes)));
    session.setPermissionCheckHandler((_wc, permission, requestingOrigin, details = {}) =>
      allowPermission(origin, permission, requestingOrigin, [details.mediaType]));
  }

  const changed = () => { ctx.send(CHANGED); onChange(); };
  const fit = () => {
    if (!view || !host || host.isDestroyed()) return;
    const [width, height] = host.getContentSize();
    view.setBounds({ x: 0, y: 0, width, height: height - (admitted ? strip.height() : 0) });
  };

  // The page underneath, while the view is over it: drags nothing, takes no input.
  const under = paint.underneath();
  const stillLocal = () => { if (host && !host.isDestroyed()) under.still(host.webContents); };
  // The local page going to `dest` IN PLACE, through its own router, and drawn there: never
  // loaded again, which is the whole window going blank and drawing again. Null when it is
  // already there; a page that cannot be routed is loaded there after all.
  function route(local, dest) {
    const at = parse(local.getURL());
    const here = at && at.pathname.replace(/\/+$/, '');
    if (!at || !/^https?:$/.test(at.protocol) || (dest === LIST_PATH ? here : `${here}${at.search}`) === dest) return null;
    const script = `history.pushState(null, '', ${JSON.stringify(dest)}); dispatchEvent(new PopStateEvent('popstate'));`
      + ' new Promise((r) => { requestAnimationFrame(() => requestAnimationFrame(r)); setTimeout(r, 300); })';
    return Promise.resolve(local.executeJavaScript(script))
      .catch(() => local.loadURL(`${at.origin}${dest}`))
      .catch(() => {});
  }

  // Take the view away and put the local page in front — at `dest`, the app's page the hosted
  // one was heading for (the project list unless it said otherwise). Idempotent. The view
  // stays over the local page until that has drawn `dest`, so nothing in between is seen.
  function detach(dest = LIST_PATH) {
    const was = host && !host.isDestroyed() ? host : null;
    const kept = host ? view : null;
    under.again();
    host = null;
    turn += 1;
    shown = false;
    if (was) was.removeListener('resize', fit);
    strip.place(null);
    // Kept and hidden (see the top of this file). Asked for again meanwhile, it is left up.
    const away = () => {
      if (kept && host && view === kept) return;
      if (kept) kept.setVisible(false);
      if (was && !was.isDestroyed()) was.webContents.focus();
    };
    const routed = was && route(was.webContents, dest);
    if (routed) routed.then(away);
    else away();
    // Ready for the next page: after the wizard, a failure or a change of look it loads again.
    if (kept && admitted) warmSoon();
    changed();
    return true;
  }
  // The gate is not something to dismiss.
  const dismiss = (dest) => admitted && detach(dest ?? undefined);

  function remember(signedIn) {
    if (remembered === signedIn) return;
    remembered = signedIn;
    try { cloudgate.remember(ctx.appDir, signedIn); } catch (e) { ctx.log({ stream: 'stderr', line: `cloud sign-in: could not be noted (${e && e.message})` }); }
  }

  // Off the screen, and whatever was on its way to it is no longer.
  function hide() {
    turn += 1;
    shown = false;
    if (view) view.setVisible(false);
  }
  function reveal() {
    if (shown || !view || !host) return;
    shown = true;
    view.setVisible(true);
    view.webContents.focus();
  }
  // `url` in the view, over the window: shown once rendered, or over its own last frame.
  function show(win, url) {
    if (host && host !== win) detach();
    if (view && !host && (home !== win || isWizard(url))) drop();
    if (!view) build(win);
    strip.place(admitted ? win : null, fit);
    onGate(!admitted); // every page: what the shell lays over it (the gate's strip, the version block) stays above the view
    const kept = host !== win;
    if (kept) {
      host = win;
      win.on('resize', fit);
    }
    fit();
    stillLocal();
    turn += 1;
    const mine = turn;
    const wc = view.webContents;
    const routed = kept && inPlace(wc, url);
    const loaded = routed ? Promise.resolve(routed).catch(() => load(wc, url)) : load(wc, url);
    loaded.catch(() => {}); // a failure is answered by did-fail-load, below
    if (shown) wc.focus();
    const revealed = paint.rendered(wc, loaded).then(() => {
      if (mine !== turn || host !== win || !view) return null;
      reveal();
      return paint.frames(wc);
    });
    return { loaded, revealed };
  }

  // `url` loaded in the view, and what its page is noted for `inPlace`.
  function load(wc, url) {
    const mine = { look: lookOf(url), wizard: isWizard(url), ok: false, done: false };
    doc = mine;
    const loaded = Promise.resolve(wc.loadURL(url));
    loaded.then(() => { mine.ok = !mine.done; mine.done = true; }, () => { mine.done = true; });
    return loaded;
  }
  // The kept view's page sent to `url` through its own router, or null when it cannot be: a
  // page that failed or is still loading, the sign-in, the wizard's document, another look.
  function inPlace(wc, url) {
    const at = parse(wc.getURL());
    const to = parse(url);
    if (!doc || !doc.ok || doc.wizard || doc.look !== lookOf(url) || isWizard(url)) return null;
    if (!at || at.origin !== origin || at.pathname === LOGIN_PATH || !to || to.origin !== origin || to.pathname === LOGIN_PATH) return null;
    for (const key of Object.keys(paint.LOOK_KEYS)) to.searchParams.delete(key);
    const dest = `${to.pathname}${to.search}${to.hash}`;
    return wc.executeJavaScript(routeTo(dest), true);
  }
  // Ended: the kept view cannot serve what is asked. Never inside the view's own will-navigate
  // (ending it there exits the app), so a tick later.
  function drop() {
    const gone = view;
    if (gone && placed && !placed.isDestroyed()) placed.contentView.removeChildView(gone);
    placed = null;
    view = null;
    home = null;
    doc = null;
    if (gone) setImmediate(() => { try { gone.webContents.close(); } catch { /* already gone */ } });
  }
  // Signed in and the local page started: the kept view loads the hosted app, hidden, so the
  // first hosted page opens in a page that is already running.
  async function warm() {
    const win = ctx.win;
    if (!admitted || host || !origin || !win || win.isDestroyed()) return;
    await paint.ask(ctx);
    const url = paint.withLook(ctx, `${origin}${WARM_PATH}`);
    if (!admitted || host || win.isDestroyed()) return;
    if (view && home !== win) drop();
    if (view && doc && !doc.wizard && doc.look === lookOf(url) && (doc.ok || !doc.done)) return; // ready, or on its way
    if (!view) build(win);
    const [width, height] = win.getContentSize();
    view.setBounds({ x: 0, y: 0, width, height: height - strip.height() });
    load(view.webContents, url).catch(() => {});
  }
  const warmSoon = () => { const timer = setTimeout(warm, WARM_DELAY_MS); if (timer && timer.unref) timer.unref(); };

  // THE GATE: nothing but the hosted sign-in. The local page is unloaded, not covered — what
  // is not there cannot be reached. `url` null keeps the page the view is already on.
  function gate(url) {
    const was = admitted;
    admitted = false;
    strip.place(null);
    if (was) onChange();
    const win = ctx.win;
    if (!win || win.isDestroyed()) return;
    if (was) Promise.resolve(win.webContents.loadURL(blank())).catch(() => {});
    // Back must not reach what the view showed before (a project, a blank): the gate page is
    // where its history starts.
    if (url) show(win, url).loaded.then(() => { if (view) view.webContents.navigationHistory.clear(); }, () => {});
    else onGate(true); // the page it stands on is the gate now (`show` says so for a new one)
  }

  // Signed in: the local page loads. The view stays only where sign-in was on the way to
  // somewhere (`next`); on the sign-in page, the list or a failure page it has nothing to show.
  function admit(confirmed, list = false) {
    admitted = true;
    onGate(false);
    if (confirmed) remember(true);
    const at = host && view ? parse(view.webContents.getURL()) : null;
    const stays = !list && !!at && at.origin === origin && at.pathname !== LOGIN_PATH && !isListRoute(origin, at.href);
    if (host && !stays) detach();
    else { strip.place(host, fit); reveal(); changed(); }
    // A gate that came down again while the page was on its way takes it away again.
    Promise.resolve(showLocal()).then(() => {
      if (admitted) warmSoon();
      else if (ctx.win && !ctx.win.isDestroyed()) ctx.win.webContents.loadURL(blank());
    }, () => {});
  }

  // The gate's ONLY way out: the server is asked, whatever the view shows. `list` is the
  // hosted page heading for its project list, which is never shown — signed in it is the
  // app's own list, and otherwise it is the sign-in page again.
  async function recheck({ list = false } = {}) {
    const mine = ++asked;
    if (list) hide();
    const { state } = await server.me();
    if (mine !== asked || admitted || !host) return;
    if (state === 'in') return void admit(true, list);
    if (state === 'out') remember(false);
    if (list) gate(login());
  }

  // The hosted page went for its project list. Answers true: the navigation is taken care of.
  function toList(url) {
    if (admitted) return dismiss(localFor(origin, url, false));
    recheck({ list: true });
    return true;
  }

  // Everywhere the view's own page goes.
  function arrived(url) {
    if (!host) return;
    if (handsBack(url)) return void toList(url);
    if (!admitted) return void recheck();
    // The hosted page signed out, or its session ended: that is the gate, where it stands.
    const at = parse(url);
    if (at && at.origin === origin && at.pathname === LOGIN_PATH) { gate(null); recheck(); }
  }

  // What a window shows first (cloudgate.atLaunch). A gate already up is left alone.
  async function enter() {
    if (!origin) return void showSentence(ctx.serverError || NOT_HTTPS);
    if (admitted) return void showLocal();
    if (host) return;
    const mine = ++asked;
    const { state } = await server.me();
    if (mine !== asked || admitted || !ctx.win || ctx.win.isDestroyed()) return;
    const verdict = cloudgate.atLaunch({ origin, state, ever: cloudgate.everSignedIn(ctx.appDir) });
    if (verdict === 'enter') return void admit(state === 'in');
    if (state === 'out') remember(false);
    gate(verdict === 'sign-in' ? login() : failed(login()));
  }

  // Log out: of the hosted server. The local page goes first, and the sign-in page comes up
  // only once the partition is empty — a page loaded with the old cookie would be let back in.
  async function signOut() {
    if (!origin) return { ok: false, error: NOT_HTTPS };
    asked += 1;
    gate(null);
    await beforeSignOut().catch(() => {}); // the cookie still works: the team pass is revoked with it
    await server.signOut().catch((e) => ctx.log({ stream: 'stderr', line: `cloud sign-out: ${e && e.message}` }));
    remember(false);
    asked += 1;
    gate(login());
    return { ok: true };
  }

  function build(win) {
    const v = new ctx.WebContentsView({ webPreferences });
    view = v;
    home = win;
    doc = null;
    // The view goes with its window; the next one builds a new one.
    win.once('closed', () => {
      if (view !== v) return;
      try { v.webContents.close(); } catch { /* already gone */ }
      view = null; home = null; placed = null; doc = null; host = null; shown = false;
    });
    // See-through wherever the hosted page's own document is (the create wizard, over the list).
    view.setBackgroundColor(paint.TRANSPARENT);
    view.setVisible(false);
    win.contentView.addChildView(view); // hidden, never moved (see the top of this file)
    placed = win;
    const wc = view.webContents;
    if (!sessionReady) secure(wc.session);
    hold(wc, (url) => !!host && handsBack(url) && toList(url));
    wc.setWindowOpenHandler(refuse);
    wc.on('did-start-navigation', (_e, url, _inPlace, isMainFrame) => { if (isMainFrame !== false && handsBack(url)) arrived(url); });
    wc.on('did-navigate', (_e, url) => { if (doc) doc.wizard = isWizard(url); arrived(url); });
    wc.on('did-navigate-in-page', (_e, url, isMainFrame) => { if (isMainFrame !== false) arrived(url); });
    // A server that does not answer: a page of the app's own, never a blank view. (-3 is a
    // navigation that was replaced by another, which is not a failure.)
    wc.on('did-fail-load', (_e, code, _text, url, isMainFrame) => {
      if (isMainFrame === false || code === -3 || String(url).startsWith('data:')) return;
      if (doc) Object.assign(doc, { ok: false, done: true });
      if (!host) return;
      ctx.log({ stream: 'stderr', line: `cloud view: could not load ${url} (${code})` });
      Promise.resolve(wc.loadURL(failed(url))).catch(() => {});
    });
    // The window has no title bar of its own: the hosted page's header is one here too.
    applyTitleBarChrome(wc);
  }

  // `done` settles once the page is on screen and drawn: the local page's wizard waits on it.
  function start(raw) {
    if (!origin) return { res: { ok: false, error: NOT_HTTPS } };
    if (!admitted) return { res: { ok: false, error: SIGN_IN_FIRST } };
    const target = cloudPath(raw);
    if (!target) return { res: { ok: false, error: 'That is not a page on your Varic server.' } };
    const win = ctx.win;
    if (!win || win.isDestroyed()) return { res: { ok: false, error: 'The app has no window yet.' } };
    if (handsBack(`${origin}${target}`)) { dismiss(localFor(origin, `${origin}${target}`, false)); return { res: { ok: true } }; }
    paint.learnFromPath(ctx, target);
    return { res: { ok: true }, done: show(win, paint.withLook(ctx, `${origin}${target}`)).revealed };
  }
  const open = (raw) => start(raw).res;

  // The hosted reads (lib/cloudread.js): the project list and who is signed in.
  // The team's keys or model server changed (written here, or seen moved on a read): a new team
  // pass first, then the page's lists read again -- so a picker never offers a key gone.
  let moving = Promise.resolve();
  const teamMoved = () => { moving = moving.catch(() => {}).then(async () => { await onChange(); ctx.send(CHANGED); }); return moving; };
  const { projects, read } = cloudread.install(ctx, ipcMain, {
    origin, server, ses: () => ctx.session.fromPartition(PARTITION), admitted: () => admitted, remember,
    ended: () => { asked += 1; remember(false); gate(login()); },
    moved: () => { teamMoved().catch(() => {}); },
  });
  const fromMain = fromAppPage(ctx); // all four answer the app's own page and nothing else (lib/sender.js)
  ipcMain.handle(CHANNELS.open, async (event, args) => {
    if (!fromMain(event)) return { ok: false, error: 'Not allowed.' };
    const { res, done } = start(args && args.path);
    await done;
    return res;
  });
  ipcMain.handle(CHANNELS.signOut, (event) => (fromMain(event) ? signOut() : { ok: false, error: 'Not allowed.' }));

  return {
    enter,
    admitted: () => admitted,
    open,
    dismiss,
    projects,
    read,
    signOut,
    // Another workspace is active (lib/cloudwrite.js): the pass first, then the page re-reads.
    // The kept view holds the old one's: it loads again.
    changed: async () => { doc = null; if (!host) warm(); await onChange(); ctx.send(CHANGED); },
    teamMoved,
    contents: () => (host && view ? view.webContents : null),
    route(dest) {
      const hosted = cloudDestination(dest);
      if (!admitted || !hosted || !origin || !ctx.win || ctx.win.isDestroyed()) return false;
      return open(hosted).ok;
    },
  };
}

module.exports = {
  install, hostedOrigin, decide, allowPermission, cloudPath, isListRoute, localFor, withoutTwin,
  cloudDestination, errorPageUrl, WARM_PATH, WARM_DELAY_MS, PARTITION, CHANNELS, CHANGED, LIST_PATH, NOT_HTTPS, SIGN_IN_FIRST,
};
