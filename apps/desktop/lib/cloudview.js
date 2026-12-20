// The TEAM PAGE: a team workspace is the hosted server's own web UI, in a view laid over the
// main window (`open`). This computer's workspaces are the local page underneath; the view goes
// away (`dismiss`) when the team page takes its "This computer" door (cloudroutes PERSONAL_PATH).
//
// That view is a REMOTE SITE running inside the app and is treated as one:
//
//   - its own persistent cookie jar (PARTITION): the hosted sign-in survives a relaunch and
//     never meets the local backend's session, which lives in the default one;
//   - sandboxed, context-isolated, and its preload is cloud-preload.js, NOT preload.js: two
//     inert values and nothing else. No `window.varic`, no ipcRenderer, so it has no channel
//     into this process, and it is never told this computer's workspace names;
//   - it may only be AT the hosted origin (`decide`). Anything else leaves for the system
//     browser through lib/externalurl.js (https only) or is dropped;
//   - it opens no window of its own;
//   - the microphone and copy-to-clipboard for the hosted origin, no other permission.
//
// Hosted sign-in is the hosted page's own /login, shown in the view when a team workspace is
// opened signed out. While it is up the shell offers Back and another server (`onGate`).
//
// HOW IT LOOKS (hidden until rendered, see-through, the local theme): lib/cloudview-paint.js.
//
// ONE VIEW PER WINDOW, KEPT, on its window from its build and never moved: a view put on a
// window after its page ran never draws again (measured on Electron 33, macOS). Taken away it is
// hidden, its page running; the next hosted page is routed there in place (`inPlace`) and shown
// once rendered. A new view boots the hosted app from nothing (2–4 s blank); signed in, it is
// warmed first. The see-through create wizard alone gets a view of its own: one that has shown
// an opaque page keeps that colour behind a see-through one.
//
// GITHUB CONNECT: the consent screen the hosted page opens with window.open leaves for the
// system browser like every other https url; the hosted page's own poll reads the grant.
//
// Electron-free like the rest of lib/: `WebContentsView`, `session` and `shell` arrive on ctx.
const path = require('path');

const cloudgate = require('./cloudgate');
const front = require('./front');
const paint = require('./cloudview-paint');
const routes = require('./cloudroutes');
const { openExternalUrl } = require('./externalurl');
const { applyTitleBarChrome } = require('./webui');
const { fromAppPage } = require('./sender');

const PARTITION = 'persist:varic-cloud';
const { parse, hostedOrigin, cloudPath, isPersonalDoor, menuDoor, cloudDestination, decide, allowPermission, LIST_PATH, HOME_PATH, PERSONAL_PATH, NEW_WORKSPACE_PATH, NOT_HTTPS } = routes;
const CHANNELS = { open: 'open-cloud', signOut: 'cloud-sign-out' };
const CHANGED = 'cloud-changed';
// Where an account is signed in or made, its code step included: the "Change server" strip is up.
const SIGN_IN_PATHS = ['/login', '/signup', '/verify-email'];
// The first workspace's step, signed in: the page has no header and no way out of its own.
const isFirstStep = (at) => at.pathname.replace(/\/+$/, '') === '/onboarding' && at.searchParams.get('mode') !== 'add';
const isSignIn = (at) => SIGN_IN_PATHS.includes(at.pathname.replace(/\/+$/, ''));
// What the kept view is warmed with once signed in.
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
const NO_MENU = { open: () => false, close: () => {}, warm: () => {} };
const isWizard = (url) => { const at = parse(url); return !!at && at.pathname === LIST_PATH && at.searchParams.get('new') === '1'; };
const lookOf = (url) => { const at = parse(url); return at ? Object.keys(paint.LOOK_KEYS).map((k) => at.searchParams.get(k)).join('|') : ''; };
const atSignIn = (origin, url) => { const at = parse(url); return !!at && at.origin === origin && isSignIn(at); };

/** lib/cloudview-paint.js's failure page, held to the hosted origin. */
function errorPageUrl(origin, failedUrl, { dark = false, vp = null } = {}) {
  return paint.errorPageUrl(origin, failedUrl, { dark, vp, backPath: PERSONAL_PATH, retryOk: (url) => decide(origin, url) === 'allow' });
}

/**
 * Register 'open-cloud' and 'cloud-sign-out' and return
 * `{ open, show, dismiss, doorHome, focus, signOut, contents, stale, route, warm, server, origin }`.
 * `open(path)` shows a team page; `dismiss()` puts this computer's page in front. `route(dest)`
 * is the deep-link hook: true when the team page took the link. `contents()` is the view's
 * webContents while it is showing, else null. `onGate(up)` runs as the hosted sign-in comes up
 * (true) and goes (false), and as the first workspace's step does ('back'); its second argument is
 * whether any team page is in front. `strip` is the update notice docked under a signed-in team page.
 * `menu` is lib/workspacemenu.js: what the page's workspace button opens.
 */
function install(ctx, ipcMain, { onGate = () => {}, strip = NO_STRIP, menu = NO_MENU }) {
  const origin = hostedOrigin(ctx.apiUrl);
  const failed = (url) => errorPageUrl(origin, url, { dark: paint.isDark(ctx, false), vp: paint.palette(ctx) });
  const server = cloudgate.hosted(() => ctx.session.fromPartition(PARTITION), origin);
  let view = null; // kept until its window closes (see the top of this file)
  let home = null; // the window it was built for
  let placed = null; // the window it is on, from its build until it ends
  let doc = null; // what its page is ({ look, wizard, ok, done }): may a route be sent there?
  let host = null; // the window the view is attached to: it is up
  let shown = false; // …and it is on screen: it is attached hidden until its page has rendered
  let turn = 0; // the newest page asked of the view; an older one's reveal is dropped
  let sessionReady = false;
  let signingIn = false; // the view is at the hosted sign-in or sign-up
  let firstStep = false; // …or at the first workspace's step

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
  // Hold the view to the hosted origin; the rest leaves for the browser or is dropped. The door
  // home is taken here and never loaded.
  function hold(wc) {
    const lock = (event, url) => {
      if (isPersonalDoor(origin, url)) { event.preventDefault(); return void doorHome(); }
      const at = menuDoor(origin, url);
      if (at) { event.preventDefault(); return void (menu.open(at) || doorHome()); }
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

  const fit = () => {
    if (!view || !host || host.isDestroyed()) return;
    const [width, height] = host.getContentSize();
    view.setBounds({ x: 0, y: 0, width, height: height - (signingIn ? 0 : strip.height()) });
  };
  // The sign-in strip while a hosted sign-in page is up; the update strip otherwise.
  function chrome(win) {
    strip.place(win && !signingIn ? win : null, fit);
    onGate(!!win && (signingIn || (firstStep && 'back')), !!win);
    fit();
  }

  // The page underneath, while the view is over it: drags nothing, takes no input.
  const under = paint.underneath();
  const stillLocal = () => { if (host && !host.isDestroyed()) under.still(host.webContents); };

  // Take the view away: this computer's page is in front. Idempotent.
  function dismiss() {
    const was = host && !host.isDestroyed() ? host : null;
    const kept = host ? view : null;
    front.write(ctx.appDir, { cloud: false });
    under.again();
    host = null;
    turn += 1;
    shown = false;
    if (was) was.removeListener('resize', fit);
    strip.place(null);
    menu.close();
    onGate(false, false);
    if (kept) kept.setVisible(false);
    if (was) was.webContents.focus();
    if (kept && !signingIn) warmSoon();
    ctx.send(CHANGED);
    return true;
  }

  // The door back to this computer: its page in front, Home rather than the New workspace page a
  // team sign-in was begun from.
  function doorHome() {
    const was = host && !host.isDestroyed() ? host : ctx.win;
    dismiss();
    const at = was && !was.isDestroyed() ? parse(was.webContents.getURL()) : null;
    if (at && at.pathname === NEW_WORKSPACE_PATH) was.webContents.loadURL(`${at.origin}${HOME_PATH}`);
    return true;
  }

  function reveal() {
    if (shown || !view || !host) return;
    shown = true;
    view.setVisible(true);
    view.webContents.focus();
  }
  // Which of the two pages needing the shell's Back `url` is; true when that changed.
  function place(url) {
    const was = [signingIn, firstStep];
    const at = parse(url);
    signingIn = atSignIn(origin, url);
    firstStep = !!at && at.origin === origin && isFirstStep(at);
    return was[0] !== signingIn || was[1] !== firstStep;
  }
  // `url` in the view, over the window: shown once rendered, or over its own last frame.
  function show(win, url) {
    if (host && host !== win) dismiss();
    if (view && !host && (home !== win || isWizard(url))) drop();
    if (!view) build(win);
    const kept = host !== win;
    if (kept) {
      host = win;
      win.on('resize', fit);
    }
    place(url);
    chrome(win);
    stillLocal();
    turn += 1;
    const mine = turn;
    const wc = view.webContents;
    const routed = kept && inPlace(wc, url);
    if (routed) front.write(ctx.appDir, { cloud: true }); // a signed-in page, already running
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
    if (!at || at.origin !== origin || isSignIn(at) || !to || to.origin !== origin || isSignIn(to)) return null;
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
  // Signed in: the kept view loads the hosted app, hidden, so the first team page opens in a
  // page that is already running.
  async function warm() {
    const win = ctx.win;
    if (host || !origin || !win || win.isDestroyed()) return;
    if ((await server.me()).state !== 'in') return;
    await paint.ask(ctx);
    const url = paint.withLook(ctx, `${origin}${WARM_PATH}`);
    if (host || win.isDestroyed()) return;
    if (view && home !== win) drop();
    if (view && doc && !doc.wizard && doc.look === lookOf(url) && (doc.ok || !doc.done)) return; // ready, or on its way
    if (!view) build(win);
    const [width, height] = win.getContentSize();
    view.setBounds({ x: 0, y: 0, width, height: height - strip.height() });
    load(view.webContents, url).catch(() => {});
  }
  const warmSoon = () => { const timer = setTimeout(() => { warm().catch(() => {}); }, WARM_DELAY_MS); if (timer && timer.unref) timer.unref(); };

  // Everywhere the view's own page goes: the door home, the sign-in coming or going.
  function arrived(url) {
    if (!host) return;
    if (isPersonalDoor(origin, url)) return void doorHome();
    if (place(url)) chrome(host);
    if (!signingIn && String(url).startsWith(origin)) server.me().then(({ state }) => { if (state === 'in') { remember(); if (host) menu.warm(); } }, () => {});
  }

  const remember = () => {
    if (host && !signingIn) front.write(ctx.appDir, { cloud: true });
    try { cloudgate.remember(ctx.appDir); } catch (e) { ctx.log({ stream: 'stderr', line: `team sign-in: could not be noted (${e && e.message})` }); }
  };

  // Log out of the team server: everything the partition stored goes, and this computer's page
  // is in front.
  async function signOut() {
    if (!origin) return { ok: false, error: NOT_HTTPS };
    dismiss();
    drop();
    await server.signOut().catch((e) => ctx.log({ stream: 'stderr', line: `team sign-out: ${e && e.message}` }));
    ctx.send(CHANGED);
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
    hold(wc);
    wc.setWindowOpenHandler(refuse);
    wc.on('did-navigate', (_e, url) => { if (doc) doc.wizard = isWizard(url); arrived(url); });
    wc.on('did-navigate-in-page', (_e, url, isMainFrame) => { if (isMainFrame !== false) arrived(url); });
    // A server that does not answer: a page of the app's own, never a blank view. (-3 is a
    // navigation that was replaced by another, which is not a failure.)
    wc.on('did-fail-load', (_e, code, _text, url, isMainFrame) => {
      if (isMainFrame === false || code === -3 || String(url).startsWith('data:')) return;
      if (doc) Object.assign(doc, { ok: false, done: true });
      if (!host) return;
      ctx.log({ stream: 'stderr', line: `team page: could not load ${url} (${code})` });
      Promise.resolve(wc.loadURL(failed(url))).catch(() => {});
    });
    // The window has no title bar of its own: the hosted page's header is one here too.
    applyTitleBarChrome(wc);
  }

  // `done` settles once the page is on screen and drawn.
  function start(raw) {
    if (!origin) return { res: { ok: false, error: ctx.serverError || NOT_HTTPS } };
    const target = cloudPath(raw);
    if (!target) return { res: { ok: false, error: 'That is not a page on your Varic server.' } };
    const win = ctx.win;
    if (!win || win.isDestroyed()) return { res: { ok: false, error: 'The app has no window yet.' } };
    if (isPersonalDoor(origin, `${origin}${target}`)) { doorHome(); return { res: { ok: true } }; }
    paint.learnFromPath(ctx, target);
    return { res: { ok: true }, done: show(win, paint.withLook(ctx, `${origin}${target}`)).revealed };
  }
  const open = (raw) => start(raw).res;
  const focus = () => { if (host && view) view.webContents.focus(); };

  const fromMain = fromAppPage(ctx); // both answer the app's own page and nothing else (lib/sender.js)
  ipcMain.handle(CHANNELS.open, async (event, args) => {
    if (!fromMain(event)) return { ok: false, error: 'Not allowed.' };
    const { res, done } = start(args && args.path);
    await done;
    return res;
  });
  ipcMain.handle(CHANNELS.signOut, (event) => (fromMain(event) ? signOut() : { ok: false, error: 'Not allowed.' }));

  return {
    open,
    show: start,
    dismiss,
    doorHome,
    focus,
    signOut,
    warm: warmSoon,
    server,
    origin,
    contents: () => (host && view ? view.webContents : null),
    // Another workspace was made active: the kept page holds the old one's data, so the next
    // page loads afresh rather than routing in it.
    stale() { doc = null; },
    // A link naming a server project: true once taken (opened, or why not said), false to park
    // it until there is a window. null: not the team page's, this computer's page takes it.
    route(dest) {
      const hosted = cloudDestination(dest);
      if (!hosted) return null;
      if (!ctx.win || ctx.win.isDestroyed()) return false;
      const res = open(hosted);
      if (!res.ok) ctx.dialog.showMessageBox(ctx.win, { type: 'warning', message: 'Varic couldn’t open that team project.', detail: res.error }).catch(() => {});
      return true;
    },
  };
}

module.exports = {
  install, hostedOrigin, decide, allowPermission, cloudPath, isPersonalDoor,
  cloudDestination, errorPageUrl, WARM_PATH, WARM_DELAY_MS, PARTITION, CHANNELS, CHANGED, LIST_PATH, HOME_PATH, PERSONAL_PATH, NOT_HTTPS,
};
