// CHANGING SERVER, the shell's half: the chooser ("Where is your Varic?"), the way to it on the
// sign-in screen, and the `varic://connect` link. What a change MEANS — what may be connected to,
// the native confirm, server.json, the relaunch — is lib/server.js's; this is only how it is asked.
//
// SHELL-DRAWN, NOT THE APP'S PAGE. The chooser must work signed out, and signed out the app's own
// page is not loaded at all (lib/cloudview.js, sign in first) — so it is a `data:` page of the
// shell's own in a small window of its own, like lib/cloudview-paint.js's failure page. It has NO
// bridge: no preload, no IPC channel. It asks by navigating to `ASK`, which the shell catches in
// will-navigate and never loads, and is answered with `executeJavaScript`.
//
// THE LINK ON THE SIGN-IN SCREEN is a strip the shell lays over the bottom of the window while
// the gate is up (`gate`), in a view of its own above the cloud view. The hosted sign-in page is a
// remote site and gets no way to open the chooser: it cannot reach the strip, and the strip's
// own navigation is the only one that opens it.
//
// THE LINK FROM THE WEB: any page can fire `varic://connect`, so a dialog it caused and that was
// answered without a switch (Cancel, or a refusal) silences every link for LINK_COOLDOWN_MS and
// that server for QUIET_MS. Every server dialog — link, chooser, the page's switch — is one at a time (`serial`).
//
// THE VERSION BLOCK (`check`, at each window): an app and server that cannot work together
// (lib/versiongate.js) get a shell page over the whole window, signed in or not, in a view of
// its own above everything else — the server's own page is the thing it cannot vouch for.
//
// Electron-free: `BrowserWindow`, `WebContentsView`, `dialog` and `shell` arrive on ctx.
const server = require('./server');
const paint = require('./cloudview-paint');
const versiongate = require('./versiongate');
const { openExternalUrl } = require('./externalurl');
const { platformKey } = require('./releases');
const { accent, colours, escapeHtml } = require('./backend/page');

const ASK = 'https://chooser.varic.invalid/';
const QUIET_MS = 60 * 1000;
const LINK_COOLDOWN_MS = 10 * 1000;
const QUIET_MAX = 64;
const PARTITION = 'varic-shell'; // in memory: the shell's own pages keep nothing
const STRIP = { width: 360, height: 28, bottom: 10 };
const CSP = "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'\">";
const FONT = 'font:14px/1.45 -apple-system,system-ui,sans-serif';

/** What the person typed, as a server origin: `{ origin }` or `{ error }`. No scheme means https.
 *  `local`: this machine is allowed (an app run from source; lib/server.js `validOrigin`). */
function typed(text, local = false) {
  const t = String(text || '').trim();
  if (!t) return { error: "Enter your server's address, like https://varic.yourcompany.com." };
  const origin = server.canonical(/^[a-z][a-z0-9+.-]*:\/\//i.test(t) ? t : `https://${t}`, { local });
  if (origin) return { origin };
  return { error: /^http:\/\//i.test(t) ? 'Varic connects only to https servers.' : "That isn't a server address. Enter one like https://varic.yourcompany.com." };
}

/** The chooser's page. `own` is the current server when it is not the default. */
function chooserUrl({ dark, palette = null, defaultName, defaultHost, own }) {
  const c = colours(dark, palette);
  const a = accent(dark, palette);
  const html = `<!doctype html><meta charset="utf-8">${CSP}<title>Change server</title><style>
body{margin:0;padding:22px 24px;${FONT};background:${c.bg};color:${c.fg}}
h1{font-size:17px;margin:0 0 14px}
.opt{display:flex;gap:10px;align-items:flex-start;padding:10px 12px;margin-bottom:8px;border-radius:8px;background:${c.fill};cursor:pointer}
.opt input[type=radio]{margin:3px 0 0}.opt span{flex:1;min-width:0}.opt small{display:block;color:${c.muted}}
#url{box-sizing:border-box;width:100%;margin-top:6px;padding:6px 8px;font:inherit;color:${c.fg};background:${c.bg};border:1px solid ${c.muted};border-radius:6px}
#msg{min-height:1.45em;margin:6px 0 0;color:${c.danger}}
.row{display:flex;justify-content:flex-end;gap:8px;margin-top:10px}
button{font:inherit;padding:5px 16px;border:0;border-radius:6px;color:${c.fg};background:${c.fill}}
#go{background:${a.bg};color:${a.fg}}button:disabled{opacity:.6}
</style><form id="f"><h1>Where is your Varic?</h1>
<label class="opt"><input type="radio" name="where" value="default"${own ? '' : ' checked'}><span><b>${escapeHtml(defaultName)}</b>${defaultName === defaultHost ? '' : `<small>${escapeHtml(defaultHost)}</small>`}</span></label>
<label class="opt"><input type="radio" name="where" value="own"${own ? ' checked' : ''}><span><b>My company's server</b>
<input id="url" type="text" inputmode="url" autocomplete="off" spellcheck="false" placeholder="https://varic.yourcompany.com" value="${escapeHtml(own || '')}"></span></label>
<p id="msg" role="alert"></p>
<div class="row"><button type="button" id="cancel">Cancel</button><button type="submit" id="go">Continue</button></div></form>
<script>
const f = document.getElementById('f'), url = document.getElementById('url'), go = document.getElementById('go'), msg = document.getElementById('msg');
const ask = (q) => { location.href = ${JSON.stringify(ASK)} + '?' + new URLSearchParams(q); };
const own = () => { f.where.value = 'own'; };
url.addEventListener('focus', own); url.addEventListener('input', own);
f.addEventListener('submit', (e) => { e.preventDefault(); if (go.disabled) return; go.disabled = true; msg.textContent = ''; ask({ where: f.where.value, server: url.value }); });
document.getElementById('cancel').onclick = () => ask({ cancel: 1 });
addEventListener('keydown', (e) => { if (e.key === 'Escape') ask({ cancel: 1 }); });
window.checking = (text) => { go.textContent = text; };
window.answer = (text) => { go.disabled = false; go.textContent = 'Continue'; msg.textContent = text; if (text && f.where.value === 'own') url.focus(); };
(f.where.value === 'own' ? url : go).focus();
</script>`;
  return `data:text/html;charset=utf-8,${encodeURIComponent(html)}`;
}

/** The strip under the sign-in: which server, and the way to another. See-through. */
function stripUrl({ dark, palette = null, host }) {
  const c = colours(dark, palette);
  const html = `<!doctype html><meta charset="utf-8">${CSP}<style>
html,body{margin:0;height:100%;background:transparent}
body{display:flex;align-items:center;justify-content:center;gap:6px;font:12px/1 -apple-system,system-ui,sans-serif;color:${c.muted};-webkit-user-select:none}
a{color:${c.fg};text-decoration:underline;text-underline-offset:2px}
</style><body>${host ? `<span>${escapeHtml(host)}</span><span>·</span>` : ''}<a href="${ASK}?open=1">Change server</a></body>`;
  return `data:text/html;charset=utf-8,${encodeURIComponent(html)}`;
}

/**
 * What a shell page asked (`url`, under ASK), answered. `c`: `row`, `run` (lib/server.js
 * `serial`), `say(fn, text)` into the chooser's page, `choose()`, `close()` the chooser,
 * `showWindow()`, `connect(origin)` (lib/server.js `connectTo`, the chooser's way), and the
 * block's `download()` and `recheck()`.
 */
async function answer(url, c) {
  const q = new URL(url).searchParams;
  if (q.has('cancel')) return void c.close();
  if (q.has('open')) return void c.choose();
  if (q.has('download')) return void (await c.download());
  if (q.has('recheck')) return void (await c.recheck());
  const pick = q.get('where') === 'default' ? { origin: c.row.defaultOrigin } : typed(q.get('server'), c.row.local);
  if (pick.error) return c.say('answer', pick.error);
  if (c.run.busy()) return c.say('answer', server.BUSY);
  c.say('checking', 'Checking…');
  const res = await c.run(() => c.connect(pick.origin));
  if (res.ok && res.current) {
    c.close();
    return void c.showWindow();
  }
  if (!res.ok) c.say('answer', res.error || '');
}

/**
 * Returns `{ switchTo, link, choose, gate, check }`:
 *   switchTo(origin)  the page's switch to a server used before (the 'switch-server' channel);
 *   link(raw)         a `varic://connect` link's server, as it came;
 *   choose()          open the chooser (menu, sign-in strip, 'choose-server');
 *   gate(up)          lib/cloudview.js `onGate`: the strip shows while the sign-in gate is up;
 *   check()           at each window: the version block, if this app and its server disagree.
 * `row` is this launch's server (lib/server.js `resolve`); `relaunch()` restarts the app.
 */
function install(ctx, { baseDir, row, relaunch, run = server.serial(), fetchFn, now = Date.now }) {
  const deps = (win, via, more) => ({ baseDir, server: row, dialog: ctx.dialog, win, relaunch, via, fetchFn, ...more });
  const live = (w) => (w && !w.isDestroyed() ? w : null);
  const tell = (text, win = live(ctx.win)) => {
    const opts = { type: 'warning', buttons: ['OK'], defaultId: 0, message: text };
    return win ? ctx.dialog.showMessageBox(win, opts) : ctx.dialog.showMessageBox(opts);
  };

  const switchTo = server.switcher(() => deps(live(ctx.win)), run);

  // A link answered without a switch (Cancel, a refusal) quiets ALL links for a while, and that
  // server — keyed by its origin, so `A.evil.com` is `a.evil.com` — for a minute. Without the
  // first, a page could fire a1.evil.com, a2.evil.com… for a fresh dialog after every Cancel.
  const quiet = new Map(); // key -> until when; oldest first, at most QUIET_MAX
  let calmUntil = 0;
  const keyOf = (raw) => server.validOrigin(raw, { local: row.local }) || String(raw).slice(0, 300);
  function hush(key) {
    calmUntil = now() + LINK_COOLDOWN_MS;
    quiet.delete(key);
    quiet.set(key, now() + QUIET_MS);
    while (quiet.size > QUIET_MAX) quiet.delete(quiet.keys().next().value);
  }
  async function link(raw) {
    const key = keyOf(raw);
    if (run.busy() || calmUntil > now() || (quiet.get(key) || 0) > now()) return null;
    // Ask first: nothing is sent to a server a web page named until the person says Connect.
    return run(async () => {
      const res = await server.connectTo(raw, deps(live(ctx.win), 'connect', { askFirst: true }));
      if (res.current) ctx.showWindow();
      if (res.ok) return res;
      if (res.error) await tell(res.error);
      hush(key);
      return res;
    });
  }

  let chooser = null;
  const say = (fn, text) => { const w = live(chooser); if (w) w.webContents.executeJavaScript(`${fn}(${JSON.stringify(text)})`, true).catch(() => {}); };
  const asked = (url) => answer(url, {
    row, run, say, choose,
    showWindow: () => ctx.showWindow(),
    download: () => { const url = blocked && blockDownload(blocked.facts); return url ? openExternalUrl(url, ctx.shell.openExternal) : null; },
    recheck,
    close: () => { if (live(chooser)) chooser.close(); },
    // Closed (Cancel, Escape, the window) while checking: the connect ends there, no dialog.
    connect: (origin) => {
      const mine = chooser;
      return server.connectTo(origin, deps(mine, 'chooser', { wanted: () => !!live(mine) && chooser === mine }));
    },
  });
  // A shell page asking (ASK) is answered; anything else it tries to load is not.
  const own = (wc) => {
    wc.on('will-navigate', (event, url) => {
      event.preventDefault();
      if (url.startsWith(ASK)) asked(url).catch((e) => ctx.log({ stream: 'stderr', line: `server chooser: ${e && e.message}` }));
    });
    // Cmd- or middle-click on the strip's link asks for a new window: the same as a click.
    wc.setWindowOpenHandler(({ url }) => {
      if (String(url).startsWith(`${ASK}?open=`)) choose();
      return { action: 'deny' };
    });
  };
  const webPreferences = { partition: PARTITION, sandbox: true, contextIsolation: true, nodeIntegration: false, webviewTag: false };

  function choose() {
    if (row.locked) return tell(server.LOCKED).then(() => ({ ok: false, error: server.LOCKED }));
    if (live(chooser)) { chooser.focus(); return { ok: true }; }
    ctx.showWindow();
    const parent = live(ctx.win);
    const dark = paint.isDark(ctx);
    chooser = new ctx.BrowserWindow({
      ...(parent ? { parent, modal: true } : {}),
      width: 440, height: 330, useContentSize: true, resizable: false, minimizable: false, maximizable: false, fullscreenable: false,
      show: false, title: 'Change server', backgroundColor: colours(dark, paint.palette(ctx)).bg, autoHideMenuBar: true, webPreferences,
    });
    const mine = chooser;
    // Not `ready-to-show`: a hidden modal child never paints, so it never fires (measured).
    mine.webContents.once('did-finish-load', () => { if (!mine.isDestroyed()) mine.show(); });
    mine.once('closed', () => { if (chooser === mine) chooser = null; });
    own(mine.webContents);
    const current = row.origin && row.origin !== row.defaultOrigin ? row.origin : '';
    mine.loadURL(chooserUrl({ dark, palette: paint.palette(ctx), defaultName: server.nameOf(row.defaultOrigin, row), defaultHost: new URL(row.defaultOrigin).host, own: current })).catch(() => {});
    return { ok: true };
  }

  let bar = null; // the strip's view, on `barOn`
  let barOn = null;
  const fitBar = () => {
    const win = live(barOn);
    if (!bar || !win) return;
    const [width, height] = win.getContentSize();
    const w = Math.min(STRIP.width, width);
    bar.setBounds({ x: Math.round((width - w) / 2), y: height - STRIP.height - STRIP.bottom, width: w, height: STRIP.height });
  };
  // Every page lib/cloudview.js shows says so here, up or down: the block goes back on top.
  function gate(up) {
    const win = live(ctx.win);
    if (!up || row.locked || !win) {
      if (bar) bar.setVisible(false);
      return raise();
    }
    if (!bar || barOn !== win) {
      const v = new ctx.WebContentsView({ webPreferences });
      bar = v;
      barOn = win;
      v.setBackgroundColor(paint.TRANSPARENT);
      own(v.webContents);
      win.on('resize', fitBar);
      win.once('closed', () => {
        try { v.webContents.close(); } catch { /* already gone */ }
        if (bar === v) { bar = null; barOn = null; }
      });
      v.webContents.loadURL(stripUrl({ dark: paint.isDark(ctx), palette: paint.palette(ctx), host: row.host })).catch(() => {});
    }
    win.contentView.addChildView(bar); // again: on top of whatever was added since (the cloud view)
    fitBar();
    bar.setVisible(true);
    raise();
  }

  // The version block: `blocked` is this launch's verdict and facts while they disagree; `wall`
  // its view, on `wallOn`. Above the strip and the cloud view, every time either comes back;
  // it holds the focus, and the window's own page under it is inert (lib/cloudview-paint.js).
  const blockDownload = (facts) => versiongate.downloadUrl(row.releasesBase, facts.version, platformKey());
  let blocked = null;
  let wall = null;
  let wallOn = null;
  let checks = 0; // only the latest check's answer counts
  const under = paint.underneath();
  const focusWall = () => { if (wall) wall.webContents.focus(); };
  const fitWall = () => {
    const win = live(wallOn);
    if (!wall || !win) return;
    const [width, height] = win.getContentSize();
    wall.setBounds({ x: 0, y: 0, width, height });
  };
  const wallUrl = () => versiongate.blockUrl({
    ask: ASK, kind: blocked.kind, dark: paint.isDark(ctx), palette: paint.palette(ctx),
    name: server.nameOf(row.origin, row), host: row.host, origin: row.origin, isCloud: row.isCloud, locked: row.locked,
    appVersion: ctx.appVersion, serverVersion: blocked.facts.version, minAppVersion: blocked.facts.min_app_version, canDownload: !!blockDownload(blocked.facts),
  });
  function raise() {
    const win = live(ctx.win);
    if (!blocked || !win) return;
    if (!wall || wallOn !== win) {
      const v = new ctx.WebContentsView({ webPreferences });
      wall = v;
      wallOn = win;
      own(v.webContents);
      win.on('resize', fitWall);
      win.on('focus', focusWall);
      win.once('closed', () => {
        try { v.webContents.close(); } catch { /* already gone */ }
        if (wall === v) { wall = null; wallOn = null; }
      });
      v.webContents.loadURL(wallUrl()).catch(() => {});
      under.still(win.webContents); // once per wall: each call inserts its no-drag sheet again
    }
    win.contentView.addChildView(wall);
    fitWall();
    wall.setVisible(true);
    focusWall();
  }
  function lift() {
    blocked = null;
    const v = wall;
    const win = live(wallOn);
    wall = null;
    wallOn = null;
    under.again();
    if (!v) return;
    if (win) {
      win.removeListener('resize', fitWall);
      win.removeListener('focus', focusWall);
      win.contentView.removeChildView(v);
    }
    try { v.webContents.close(); } catch { /* already gone */ }
  }
  async function check(fresh = false) {
    const mine = ++checks;
    const facts = await server.version(row.origin, fetchFn, { fresh });
    if (mine !== checks) return blocked ? blocked.kind : 'ok';
    if (versiongate.inconsistent(facts)) ctx.log({ stream: 'stderr', line: `server: ${row.origin} names min_app_version ${facts.min_app_version} above its own version ${facts.version}; not blocking` });
    const kind = versiongate.verdict(ctx.appVersion, facts);
    if (kind === 'ok') {
      lift();
      return kind;
    }
    const changed = blocked && blocked.kind !== kind;
    blocked = { kind, facts };
    if (changed && wall) wall.webContents.loadURL(wallUrl()).catch(() => {});
    raise();
    return kind;
  }
  async function recheck() {
    if ((await check(true)) !== 'ok' && wall) wall.webContents.executeJavaScript(`still(${JSON.stringify(`Still on ${blocked.facts.version}.`)})`, true).catch(() => {});
  }

  return { switchTo, link, choose, gate, check: () => check() };
}

module.exports = { install, answer, typed, chooserUrl, stripUrl, ASK, STRIP, QUIET_MS, LINK_COOLDOWN_MS, QUIET_MAX };
