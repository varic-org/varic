// The update notice INSIDE A CLOUD PROJECT. The cloud view (lib/cloudview.js) is the hosted
// server's own page, with no `window.varic`, so the app page's Update button and behind strip are
// not there. This strip is the shell's: docked under the cloud view (which gives it the room,
// `height()`), while that view is up and the sign-in gate and the version block are not.
//
// SHELL-DRAWN, NO BRIDGE — lib/serverchoose.js's strip, copied: a `data:` page, no preload, no
// IPC. A press navigates to `ASK` + its action, caught in will-navigate and never loaded; the
// shell answers by drawing the page again in its new state.
//
// What it says comes from lib/updates.js: the update found or downloaded (`ctx.onShellUpdate`),
// and the server's version, read fresh when a cloud view opens and on every re-check
// (`ctx.onServerVersion`). Nothing installs on its own: only "Update and restart".
//
// Electron-free: `WebContentsView` and `nativeTheme` arrive on ctx.
const updates = require('./updates');
const paint = require('./cloudview-paint');
const { accent, colours, escapeHtml } = require('./backend/page');

const ASK = 'https://update.varic.invalid/';
const HEIGHT = 32;
const CSP = "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'\">";
const FONT = '-apple-system,system-ui,sans-serif';
const webPreferences = { partition: 'varic-shell', sandbox: true, contextIsolation: true, nodeIntegration: false, webviewTag: false };

// apps/frontend/src/utils/appBehindServer.ts, carried here (the shell cannot import TS): an app
// on an older release than its server. A pre-release or an unreadable version says nothing.
const SEMVER = /^(\d+)\.(\d+)\.(\d+)$/;
const parts = (v) => { const m = typeof v === 'string' ? SEMVER.exec(v.trim()) : null; return m ? m.slice(1).map(Number) : null; };
function behindServer(appVersion, serverVersion) {
  const a = parts(appVersion);
  const s = parts(serverVersion);
  if (!a || !s || (a[0] - s[0] || a[1] - s[1] || a[2] - s[2]) >= 0) return null;
  return { app: appVersion, server: serverVersion, key: `${appVersion}->${serverVersion}` };
}

const v = (version) => `<b>v${escapeHtml(version)}</b>`;
/** What the strip says, the highest state first, or null. `key` is what Later hides. */
function stripState({ update, behind, installing = null }) {
  if (installing) {
    return { kind: 'installing', key: null, later: false, text: `Installing Varic ${v(installing)}. It closes and reopens in about a minute.`, main: { label: 'Installing…', disabled: true } };
  }
  if (update && update.ready) {
    return { kind: 'ready', key: `${update.version}:true`, later: true, text: `Varic ${v(update.version)} is ready.`, main: { label: 'Update and restart', ask: 'update', aria: `Update Varic to v${update.version} and restart` } };
  }
  if (update) return { kind: 'found', key: `${update.version}:false`, later: true, text: `Varic ${v(update.version)} is available.`, main: { label: 'Download…', ask: 'update' } };
  if (behind) {
    return { kind: 'behind', key: behind.key, later: true, text: `This server is ${v(behind.server)}; this app is ${v(behind.app)}. Update the app to get what is new.`, main: { label: 'Download…', ask: 'download' } };
  }
  return null;
}

function stripUrl(state, { dark, palette = null }) {
  const c = colours(dark, palette);
  const a = accent(dark, palette);
  const { main } = state;
  const later = state.later ? '<button type="button" id="later" data-ask="later" aria-label="Hide update notice until it changes">Later</button>' : '';
  const go = main.disabled
    ? `<button type="button" id="go" aria-disabled="true">${escapeHtml(main.label)}</button>`
    : `<button type="button" id="go" data-ask="${main.ask}"${main.aria ? ` aria-label="${escapeHtml(main.aria)}"` : ''}>${escapeHtml(main.label)}</button>`;
  const html = `<!doctype html><html lang="en"><meta charset="utf-8">${CSP}<title>Update</title><style>
html,body{margin:0;height:100%;overflow:hidden}
body{box-sizing:border-box;display:flex;align-items:center;gap:8px;padding:0 16px;background:${c.fill};border-top:1px solid ${c.soft};color:${c.fg};font:400 12px/1 ${FONT};-webkit-user-select:none}
p{flex:1;min-width:0;margin:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
b{font-weight:600}
button{height:24px;padding:0 10px;border:0;border-radius:6px;font:500 12px/1 ${FONT};flex-shrink:0}
#go{background:${a.bg};color:${a.fg}}
#later{background:transparent;color:${c.muted}}#later:hover{background:${c.soft}}
[aria-disabled=true]{opacity:.6}
button:focus-visible{outline:2px solid ${a.bg};outline-offset:2px}
</style><body role="status" aria-live="polite"><p>${state.text}</p>${later}${go}
<script>for (const b of document.querySelectorAll('[data-ask]')) b.onclick = () => { location.href = ${JSON.stringify(ASK)} + b.dataset.ask; };</script>`;
  return `data:text/html;charset=utf-8,${encodeURIComponent(html)}`;
}

/**
 * Returns `{ place, height, block }`:
 *   place(win, refit)  lib/cloudview.js: its view is up on `win` (null: it is not); `refit()`
 *                      lays the cloud view out again when the strip comes or goes;
 *   height()           the room the strip takes under the cloud view: HEIGHT or 0;
 *   block(up)          lib/serverchoose.js `onBlock`: the version block is up, the strip hides.
 */
function install(ctx) {
  let update = updates.shellUpdateAvailable();
  let behind = null;
  let installing = null;
  let later = null; // the key Later hid, this launch only
  let on = null; // the window the cloud view is up on
  let refit = () => {};
  let view = null;
  let viewOn = null;
  let drawn = null;
  let blocked = false;

  const state = () => {
    const s = stripState({ update, behind, installing });
    return s && !(s.later && s.key === later) ? s : null;
  };
  const height = () => (state() && !blocked ? HEIGHT : 0);

  const fit = () => {
    if (!view || viewOn.isDestroyed()) return;
    const [width, h] = viewOn.getContentSize();
    view.setBounds({ x: 0, y: h - HEIGHT, width, height: HEIGHT });
  };

  function build(win) {
    const v = new ctx.WebContentsView({ webPreferences });
    view = v;
    viewOn = win;
    drawn = null;
    // Docked beside the cloud view, never over it: added once, never moved.
    win.contentView.addChildView(v);
    win.on('resize', fit);
    win.once('closed', () => {
      try { v.webContents.close(); } catch { /* already gone */ }
      if (view === v) { view = null; viewOn = null; }
    });
    v.webContents.on('will-navigate', (event, url) => {
      event.preventDefault();
      if (url.startsWith(ASK)) act(url.slice(ASK.length));
    });
    v.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
  }

  function redraw() {
    const s = on && !on.isDestroyed() && !blocked ? state() : null;
    if (s) {
      if (!view || viewOn !== on) build(on);
      const url = stripUrl(s, { dark: paint.isDark(ctx), palette: paint.palette(ctx) });
      if (url !== drawn) {
        drawn = url;
        view.webContents.loadURL(url).catch(() => {});
      }
      fit();
    }
    if (view) view.setVisible(!!s);
    refit();
  }

  // Only what the page in front offers: a stale page's ask, or the disabled button's, is not.
  function act(what) {
    const s = state();
    if (!s || !(what === 'later' ? s.later : s.main.ask === what)) return;
    if (what === 'later') later = s.key;
    else if (what === 'download') ctx.openDownloadPage();
    else {
      if (s.kind === 'ready') installing = update.version;
      // It could not (nothing staged opens the download page): back to what it said.
      ctx.installShellUpdate().then((r) => r.ok, () => false).then((ok) => {
        if (ok) return;
        installing = null;
        redraw();
      });
    }
    redraw();
  }

  const seen = (facts) => {
    if (!facts.version) return;
    behind = behindServer(ctx.appVersion, facts.version);
    redraw();
  };

  function place(win, fitCloud) {
    const opened = !!win && on !== win;
    on = win || null;
    if (fitCloud) refit = fitCloud;
    redraw();
    if (opened) updates.readServerVersion(ctx).then(seen, () => {});
  }

  ctx.onShellUpdate = (u) => { update = u; redraw(); };
  ctx.onServerVersion = seen;
  ctx.onTheme = redraw;
  ctx.nativeTheme.on('updated', redraw);
  const block = (up) => { blocked = up; redraw(); };
  return { place, height, block };
}

module.exports = { install, stripState, stripUrl, behindServer, ASK, HEIGHT };
