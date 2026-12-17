// How the cloud view (lib/cloudview.js) LOOKS as it comes and goes. Three things, none of
// them about where the view may be — that stays in cloudview.js.
//
// NO BLINK. A view put over the window before its page has drawn is a white rectangle, then
// the hosted page's first frame (dark, whatever the theme), then the page. So the view is
// attached HIDDEN and shown once its page has rendered: loaded, and the app inside it has
// mounted (`RENDERED`). A hidden view runs no animation frames (measured on Electron 33, still applied:
// requestAnimationFrame never fires while it is hidden or off the window), so what is DRAWN
// is asked only after it is shown (`frames`) — and that is what the caller waits on, with its
// own page still under the see-through view. Both are bounded: a page that never says so is
// shown anyway.
//
// SEE-THROUGH. The view's own background is transparent (cloudview.js `build`), so a hosted
// page with a transparent document — the create wizard — shows the local page under it, and
// in the frame between "shown" and "drawn" the window shows the local page, not white.
//
// THE LOOK. The local page's theme goes to the hosted page as two query keys (`LOOK_KEYS`),
// on the paths the local page asks for and on every address the shell opens itself. The
// shell's own pages are drawn in it too (lib/backend/page.js `colours`). What the local page
// was last seen in is kept in the app data dir, because at launch — the sign-in gate — there
// is no local page to ask. Never seen: the system's appearance. The shell's own pages take
// their palette from the View menu's stored choice (lib/theme.js), there from the first launch.
//
// Electron-free: `nativeTheme` arrives on ctx.
const fs = require('fs');
const path = require('path');

const { accent, colours, escapeHtml } = require('./backend/page');
const { readTheme } = require('./theme');

const REVEAL_TIMEOUT_MS = 2500;
const FRAMES_TIMEOUT_MS = 1200;
const LOOK_FILE = 'cloud-look.json';
// apps/frontend/index.html reads these before first paint, on the cloud view only.
const LOOK_KEYS = { vt: ['light', 'dark'], vp: ['classic', 'iris'] };
const TRANSPARENT = '#00000000';

// Rendered: the app inside the page has mounted. All a hidden page can say — a dialog is not
// in it yet, because what mounts one waits on a frame (measured: asked for more, a hidden
// view sat out the whole timeout).
const RENDERED = "new Promise((done) => { const root = document.getElementById('root'); const there = () => !root || root.childElementCount > 0;"
  + ' if (there()) return done(true); const seen = new MutationObserver(() => { if (there()) { seen.disconnect(); done(true); } });'
  + ' seen.observe(root, { childList: true }); })';
// Drawn, asked of a page that is on screen: something is where the eye is (the middle of the
// page is no longer the bare document — a see-through page is empty until its dialog comes),
// two frames have passed, and what was fading in has arrived. The caller's own dialog goes at
// once when this answers: answering before the fade-in ends showed the bare list between the
// two (measured, a bright frame); after it, the two scrims overlap for the length of the fade.
const DRAWN = "new Promise((done) => { const bare = [document.documentElement, document.body, document.getElementById('root'), null];"
  + ' const frame = () => new Promise(requestAnimationFrame);'
  + ' const wait = () => (bare.includes(document.elementFromPoint(innerWidth / 2, innerHeight / 2)) ? frame().then(wait) : frame().then(frame));'
  + ' wait().then(() => Promise.allSettled(document.getAnimations().map((a) => a.finished))).then(() => done(true)); })';
const LOCAL_LOOK = "({ dark: document.documentElement.classList.contains('dark'), palette: document.documentElement.getAttribute('data-palette') })";

/** `work`, or 'timeout' after `ms`. Never rejects. */
function within(work, ms) {
  let timer;
  const late = new Promise((resolve) => { timer = setTimeout(resolve, ms, 'timeout'); });
  return Promise.race([Promise.resolve(work).catch(() => 'failed'), late]).finally(() => clearTimeout(timer));
}

/** Resolves when the page `loaded` is for has rendered — or the failure page put in its
 *  place has (cloudview.js answers did-fail-load with one) — or after `ms`. */
function rendered(wc, loaded, ms = REVEAL_TIMEOUT_MS) {
  const settled = Promise.resolve(loaded).catch(() => new Promise((resolve) => { wc.once('did-finish-load', resolve); }));
  return within(settled.then(() => wc.executeJavaScript(RENDERED, true)), ms);
}

/** The page of a view that is on screen has drawn, or `ms` have passed. */
const frames = (wc, ms = FRAMES_TIMEOUT_MS) => within(wc.executeJavaScript(DRAWN, true), ms);

const one = (key, value) => (LOOK_KEYS[key].includes(value) ? value : null);

/** May a path carry this query? `vt` / `vp` at most once each, and only a value on the list. */
function lookOk(searchParams) {
  return Object.keys(LOOK_KEYS).every((key) => {
    const values = searchParams.getAll(key);
    return values.length === 0 || (values.length === 1 && !!one(key, values[0]));
  });
}

function saved(appDir) {
  try {
    const { vt, vp } = JSON.parse(fs.readFileSync(path.join(appDir, LOOK_FILE), 'utf8'));
    return one('vt', vt) ? { vt, vp: one('vp', vp) } : null;
  } catch {
    return null;
  }
}

/** The look to draw in: the local page's as last seen, else the system's, else none known. */
function look(ctx) {
  const was = saved(ctx.appDir);
  if (was) return was;
  return ctx.nativeTheme ? { vt: ctx.nativeTheme.shouldUseDarkColors ? 'dark' : 'light', vp: null } : null;
}

const isDark = (ctx, fallback = true) => { const now = look(ctx); return now ? now.vt === 'dark' : fallback; };
/** The palette the shell's own pages are drawn in: the one picked in the View menu, else the default. */
const palette = (ctx) => readTheme(ctx.appDir);

function learn(ctx, { vt, vp }) {
  if (!one('vt', vt)) return;
  const next = { vt, vp: one('vp', vp) };
  const was = saved(ctx.appDir);
  if (was && was.vt === next.vt && was.vp === next.vp) return;
  try {
    fs.mkdirSync(ctx.appDir, { recursive: true });
    fs.writeFileSync(path.join(ctx.appDir, LOOK_FILE), `${JSON.stringify(next)}\n`);
  } catch { /* the next launch starts in the system's appearance */ }
  if (ctx.onTheme) ctx.onTheme(); // the shell's own update strip (lib/updatestrip.js)
}

/** Learn the look from a path the local page asked for (it puts its own on every one). */
function learnFromPath(ctx, target) {
  const q = new URL(target, 'https://hosted.invalid').searchParams;
  if (q.has('vt')) learn(ctx, { vt: q.get('vt'), vp: q.get('vp') });
}

/** Ask the local page itself, when the window's page is the app and not one of the shell's. */
async function ask(ctx) {
  const win = ctx.win;
  const wc = win && !win.isDestroyed() ? win.webContents : null;
  if (!wc || typeof wc.executeJavaScript !== 'function' || !/^https?:/.test(wc.getURL())) return;
  const seen = await Promise.resolve(wc.executeJavaScript(LOCAL_LOOK, true)).catch(() => null);
  if (seen && typeof seen === 'object') learn(ctx, { vt: seen.dark ? 'dark' : 'light', vp: seen.palette });
}

/** `url` carrying the look, for an address the shell opens itself. A page that is not on a
 *  web server (the failure page), and a look nobody knows, leave it as it is. */
function withLook(ctx, url) {
  const now = look(ctx);
  let at;
  try { at = new URL(url); } catch { return url; }
  if (!now || !/^https?:$/.test(at.protocol)) return url;
  at.searchParams.set('vt', now.vt);
  // The palette the address itself asks for (the local page's own, on a path it sent), else
  // the one the shell's pages are drawn in — never the one last seen, which can be stale.
  if (!at.searchParams.has('vp')) at.searchParams.set('vp', palette(ctx));
  return at.href;
}

// A drag region belongs to the WINDOW, not to the page that declared it: the local page's
// header (and the whole starting page) would swallow every real click on the view
// laid over it (seen: the sign-in's email field could not be clicked). While the view is
// up, the page underneath drags nothing — and, because a see-through view leaves it in
// sight, is `inert`: no focus, no key, no click. A page that loads meanwhile is told again.
const NO_DRAG = '*, *::before, *::after { -webkit-app-region: no-drag !important; }';
const inert = (contents, on) => Promise.resolve(contents.executeJavaScript(`document.documentElement.inert = ${on}`, true)).catch(() => {});
const gone = (contents) => !!contents.isDestroyed && contents.isDestroyed();

/** `still(contents)` holds the window's own page still; `again()` lets it go. */
function underneath() {
  let held = null; // { contents, key: Promise<string>, again }
  function still(contents) {
    if (!contents || typeof contents.insertCSS !== 'function') return;
    inert(contents, true);
    const key = Promise.resolve(contents.insertCSS(NO_DRAG)).catch(() => null);
    if (held && held.contents === contents) held.key = key;
    else {
      const again = () => still(contents);
      held = { contents, again, key };
      contents.on('did-finish-load', again);
    }
  }
  function again() {
    const was = held;
    held = null;
    if (!was || gone(was.contents)) return;
    was.contents.removeListener('did-finish-load', was.again);
    inert(was.contents, false);
    was.key.then((key) => { if (key && !gone(was.contents)) return was.contents.removeInsertedCSS(key); return null; }).catch(() => {});
  }
  return { still, again };
}

/** What the view shows when the hosted server cannot be reached. Self-contained (`data:`),
 *  and its two ways out are plain links the view's own lock already understands: Retry is the
 *  page that failed, and "Back to projects" is the hosted list — which is never shown.
 *  At the gate (`gate`) there is nothing to go back to: Retry is the one way on.
 *  `retryOk(url)` says whether the failed page is one the view may be at. */
function errorPageUrl(origin, failedUrl, { gate = false, dark = false, vp = null, retryOk, listPath }) {
  const c = colours(dark, vp);
  const a = accent(dark, vp);
  const retry = retryOk(failedUrl) ? failedUrl : `${origin}/`;
  const button = 'display:inline-block;margin:1.4em .4em 0;padding:.5em 1.4em;border-radius:6px;text-decoration:none;-webkit-app-region:no-drag;';
  const html = '<!doctype html><meta charset="utf-8"><title>Varic</title>'
    + '<body style="margin:0;height:100vh;display:flex;align-items:center;justify-content:center;'
    + `font:15px/1.5 -apple-system,system-ui,sans-serif;background:${c.bg};color:${c.fg};-webkit-app-region:drag">`
    + '<div style="max-width:34em;padding:0 2em;text-align:center"><h1 style="font-size:20px;margin:0 0 .4em">Can’t reach your Varic server</h1>'
    + `<p style="margin:0;color:${c.muted}">${escapeHtml(origin)} did not answer. ${gate ? 'Varic needs it to sign you in.' : 'Your projects on this computer are not affected.'}</p>`
    + `<a id="retry" href="${escapeHtml(retry)}" style="${button}background:${a.bg};color:${a.fg}">Retry</a>`
    + `${gate ? '' : `<a id="back" href="${escapeHtml(`${origin}${listPath}`)}" style="${button}background:${c.fill};color:${c.fg}">Back to projects</a>`}</div></body>`;
  return `data:text/html;charset=utf-8,${encodeURIComponent(html)}`;
}

module.exports = {
  rendered, frames, within, underneath, lookOk, look, isDark, palette, learn, learnFromPath, ask, withLook, errorPageUrl,
  REVEAL_TIMEOUT_MS, LOOK_KEYS, LOOK_FILE, TRANSPARENT, RENDERED, DRAWN,
};
