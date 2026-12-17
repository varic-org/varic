// CHANGING SERVER, the shell's half: the chooser ("Where is your Varic?"), the way to it on the
// sign-in screen, the `varic://connect` link, and the first launch's welcome. What a change MEANS — what may be connected to,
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
// THE WELCOME (`welcome`): a build with no default server (the public app), on no server yet,
// opens straight on a shell page over the whole window that asks for one — the chooser's
// field and protocol, the version block's place. No sign-in, no strip, no version check behind
// it; "Change server…" brings it forward rather than open a chooser over it.
//
// THE VERSION BLOCK (`check`, at each window): an app and server that cannot work together
// (lib/versiongate.js) get a shell page over the whole window, signed in or not, in a view of
// its own above everything else — the server's own page is the thing it cannot vouch for.
//
// Electron-free: `BrowserWindow`, `WebContentsView`, `dialog` and `shell` arrive on ctx.
const server = require('./server');
const { parse } = require('./cloudroutes');
const paint = require('./cloudview-paint');
const versiongate = require('./versiongate');
const { openExternalUrl } = require('./externalurl');
const { platformKey } = require('./releases');
const { accent, colours, escapeHtml } = require('./backend/page');
const { stillMark } = require('./backend/mark');

const ASK = 'https://chooser.varic.invalid/';
const QUIET_MS = 60 * 1000;
const LINK_COOLDOWN_MS = 10 * 1000;
const QUIET_MAX = 64;
const PARTITION = 'varic-shell'; // in memory: the shell's own pages keep nothing
const STRIP = { width: 360, height: 28, bottom: 10 };
const CSP = "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'\">";
const FONT = 'font:14px/1.45 -apple-system,system-ui,sans-serif';
const SETUP_URL = 'https://docs.varic.ai/install/server'; // apps/docs/install/server.md
const PLACEHOLDER = 'https://varic.yourcompany.com';
const FIELD = `type="text" aria-describedby="msg" inputmode="url" autocomplete="off" spellcheck="false" placeholder="${PLACEHOLDER}"`;

/** What the person typed, as a server origin: `{ origin }` or `{ error }`. No scheme means https.
 *  `local`: this machine is allowed (an app run from source; lib/server.js `validOrigin`). */
function typed(text, local = false) {
  const t = String(text || '').trim();
  if (!t) return { error: `Enter your server's address, like ${PLACEHOLDER}.` };
  const full = /^[a-z][a-z0-9+.-]*:\/\//i.test(t) ? t : `https://${t}`;
  const origin = server.canonical(full, { local });
  if (origin) return { origin };
  if (/^http:\/\//i.test(t)) return { error: 'Varic connects only to https servers.' };
  const host = (parse(full) || {}).hostname || '';
  if (/^\d+(\.\d+){3}$/.test(host) || host.startsWith('[')) return { error: "Use the server's name, not its IP address." };
  return { error: `That isn't a server address. Enter one like ${PLACEHOLDER}.` };
}

/** The chooser's page. `own` is the current server when it is not the default. A build with no
 *  default server (`defaultHost` empty) asks for one address alone: no radios. */
function chooserUrl({ dark, palette = null, defaultName, defaultHost, own }) {
  const c = colours(dark, palette);
  const a = accent(dark, palette);
  const value = escapeHtml(own || '');
  const where = defaultHost
    ? `<label class="opt"><input type="radio" name="where" value="default"${own ? '' : ' checked'}><span><b>${escapeHtml(defaultName)}</b>${defaultName === defaultHost ? '' : `<small>${escapeHtml(defaultHost)}</small>`}</span></label>
<label class="opt"><input type="radio" name="where" value="own"${own ? ' checked' : ''}><span><b>My company's server</b>
<input id="url" aria-label="Server address" ${FIELD} value="${value}"></span></label>`
    : `<label for="url">Server address</label><input id="url" ${FIELD} value="${value}">`;
  const html = `<!doctype html><meta charset="utf-8">${CSP}<title>Change server</title><style>
body{margin:0;padding:22px 24px;${FONT};background:${c.bg};color:${c.fg}}
h1{font-size:17px;margin:0 0 14px}
label[for=url]{display:block;font-size:13px;font-weight:600;margin-bottom:6px}
.opt{display:flex;gap:10px;align-items:flex-start;padding:10px 12px;margin-bottom:8px;border-radius:8px;background:${c.fill};cursor:pointer}
.opt input[type=radio]{margin:3px 0 0}.opt span{flex:1;min-width:0}.opt small{display:block;color:${c.muted}}
#url{box-sizing:border-box;width:100%;margin-top:6px;padding:6px 8px;font:inherit;color:${c.fg};background:${c.bg};border:1px solid ${c.muted};border-radius:6px}
#msg{min-height:1.45em;margin:6px 0 0;color:${c.danger}}
.row{display:flex;justify-content:flex-end;gap:8px;margin-top:10px}
button{font:inherit;padding:5px 16px;border:0;border-radius:6px;color:${c.fg};background:${c.fill}}
#go{background:${a.bg};color:${a.fg}}button:disabled{opacity:.6}
</style><form id="f"><h1>Where is your Varic?</h1>
${where}
<p id="msg" role="alert"></p>
<div class="row"><button type="button" id="cancel">Cancel</button><button type="submit" id="go">Continue</button></div></form>
<script>
const f = document.getElementById('f'), url = document.getElementById('url'), go = document.getElementById('go'), msg = document.getElementById('msg');
const ask = (q) => { location.href = ${JSON.stringify(ASK)} + '?' + new URLSearchParams(q); };
const where = () => (f.where ? f.where.value : 'own');
const own = () => { if (f.where) f.where.value = 'own'; };
url.addEventListener('focus', own); url.addEventListener('input', own);
f.addEventListener('submit', (e) => { e.preventDefault(); if (go.disabled) return; go.disabled = true; msg.textContent = ''; ask({ where: where(), server: url.value }); });
document.getElementById('cancel').onclick = () => ask({ cancel: 1 });
addEventListener('keydown', (e) => { if (e.key === 'Escape') ask({ cancel: 1 }); });
window.checking = (text) => { go.textContent = text; };
window.answer = (text) => { go.disabled = false; go.textContent = 'Continue'; msg.textContent = text; if (text && where() === 'own') url.focus(); };
(where() === 'own' ? url : go).focus();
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

/** The first launch's page: the person's server address, checked by the shell (ASK, like the
 *  chooser), and the way to set one up. No Cancel: there is nothing to go back to. */
function welcomeUrl({ dark, palette = null, appVersion }) {
  const c = colours(dark, palette);
  const a = accent(dark, palette);
  const html = `<!doctype html><html lang="en"><meta charset="utf-8">${CSP}<title>Varic</title><style>
html,body{margin:0;height:100%}
body{display:flex;flex-direction:column;align-items:center;justify-content:center;font:15px/1.5 -apple-system,system-ui,sans-serif;background:${c.bg};color:${c.fg};-webkit-app-region:drag}
main{display:flex;flex-direction:column;align-items:center;gap:18px;width:100%;max-width:360px;padding:0 32px;box-sizing:content-box;text-align:center}
h1{font-size:20px;line-height:1.3;font-weight:600;margin:0}
p{margin:0}
form{width:100%;margin-top:6px;text-align:left}
label{display:block;font-size:13px;font-weight:600;margin-bottom:6px}
input,button,a{-webkit-app-region:no-drag}
input{box-sizing:border-box;width:100%;padding:8px 10px;font:inherit;font-size:14px;color:${c.fg};background:${c.bg};border:1px solid ${c.muted};border-radius:6px}
input:focus-visible,button:focus-visible,a:focus-visible{outline:2px solid ${a.bg};outline-offset:2px}
#msg{min-height:1.45em;margin:6px 0 8px;font-size:13px;line-height:1.45;color:${c.danger}}
button{width:100%;font:inherit;font-size:14px;padding:8px;border:0;border-radius:6px;background:${a.bg};color:${a.fg}}
button:disabled{opacity:.6}
#setup{display:inline-block;margin-top:16px;font-size:13px;color:${c.muted};text-decoration:underline;text-underline-offset:2px}
footer{position:fixed;left:0;right:0;bottom:24px;text-align:center;font:12px ui-monospace,SFMono-Regular,Menlo,monospace;color:${c.muted}}
</style><body><main>${stillMark()}
<h1>Connect to your Varic server</h1>
<p>Enter your Varic server's address to sign in.</p>
<form id="f"><label for="url">Server address</label>
<input id="url" autofocus aria-describedby="msg" inputmode="url" autocomplete="off" spellcheck="false" placeholder="${PLACEHOLDER}" type="text">
<p id="msg" role="alert"></p>
<button type="submit" id="go">Connect</button>
<a id="setup" href="${ASK}?setup=1">No server yet? Set one up ↗</a></form></main>
<footer>Varic ${escapeHtml(appVersion)}</footer>
<script>
const f = document.getElementById('f'), url = document.getElementById('url'), go = document.getElementById('go'), msg = document.getElementById('msg');
f.addEventListener('submit', (e) => {
  e.preventDefault();
  if (go.disabled) return;
  go.disabled = true; go.setAttribute('aria-busy', 'true'); url.readOnly = true; msg.textContent = '';
  location.href = ${JSON.stringify(ASK)} + '?' + new URLSearchParams({ server: url.value });
});
window.checking = (text) => { go.textContent = text; };
window.answer = (text) => { go.disabled = false; go.removeAttribute('aria-busy'); url.readOnly = false; go.textContent = 'Connect'; msg.textContent = text; url.focus(); };
url.focus();
</script>`;
  return `data:text/html;charset=utf-8,${encodeURIComponent(html)}`;
}

/**
 * What a shell page asked (`url`, under ASK), answered. `c`: `row`, `run` (lib/server.js
 * `serial`), `say(fn, text)` into the chooser's page, `choose()`, `close()` the chooser,
 * `showWindow()`, `connect(origin)` (lib/server.js `connectTo`, the chooser's way), the
 * block's `download()` and `recheck()`, and the welcome's `setup()`.
 */
async function answer(url, c) {
  const q = new URL(url).searchParams;
  if (q.has('cancel')) return void c.close();
  if (q.has('open')) return void c.choose();
  if (q.has('setup')) return void (await c.setup());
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
 * Returns `{ switchTo, link, choose, gate, check, welcome }`:
 *   switchTo(origin)  the page's switch to a server used before (the 'switch-server' channel);
 *   link(raw)         a `varic://connect` link's server, as it came;
 *   choose()          open the chooser (menu, sign-in strip, 'choose-server');
 *   gate(up)          lib/cloudview.js `onGate`: the strip shows while the sign-in gate is up;
 *   check()           at each window: the version block, if this app and its server disagree;
 *   welcome()         at each window while there is no server (lib/server.js `needsServer`).
 * `row` is this launch's server (lib/server.js `resolve`); `relaunch()` restarts the app.
 * `onBlock(up)`: the version block went up or came down (lib/updatestrip.js hides under it).
 */
function install(ctx, { baseDir, row, relaunch, run = server.serial(), fetchFn, now = Date.now, onBlock = () => {} }) {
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
  let hello = null; // the welcome: a `cover` while there is no server
  // `from`: the page that asked — the welcome, or the chooser (the strip and the block ask
  // nothing that is answered in words).
  const asked = (url, from) => {
    const welcomed = from === 'welcome';
    const mine = welcomed ? hello : chooser;
    const page = () => (welcomed ? hello && hello.view : live(chooser));
    return answer(url, {
      row, run, choose,
      say: (fn, text) => { const p = page(); if (p) p.webContents.executeJavaScript(`${fn}(${JSON.stringify(text)})`, true).catch(() => {}); },
      showWindow: () => ctx.showWindow(),
      download: () => { const url = blocked && blockDownload(blocked.facts); return url ? openExternalUrl(url, ctx.shell.openExternal) : null; },
      recheck,
      setup: () => openExternalUrl(SETUP_URL, ctx.shell.openExternal),
      close: () => { if (!welcomed && live(chooser)) chooser.close(); },
      // Closed (Cancel, Escape, the window) while checking: the connect ends there, no dialog.
      // The welcome's confirm is over the window it covers.
      connect: (origin) => server.connectTo(origin, welcomed
        ? deps(live(ctx.win), 'chooser', { wanted: () => hello === mine })
        : deps(mine, 'chooser', { wanted: () => !!live(mine) && chooser === mine })),
    });
  };
  // A shell page asking (ASK) is answered; anything else it tries to load is not.
  const own = (wc, from = 'chooser') => {
    const ask = (url) => asked(url, from).catch((e) => ctx.log({ stream: 'stderr', line: `server chooser: ${e && e.message}` }));
    wc.on('will-navigate', (event, url) => {
      event.preventDefault();
      if (url.startsWith(ASK)) ask(url);
    });
    // Cmd- or middle-click on a link asks for a new window: the same as a click.
    wc.setWindowOpenHandler(({ url }) => {
      if (String(url).startsWith(`${ASK}?open=`) || String(url).startsWith(`${ASK}?setup=`)) ask(String(url));
      return { action: 'deny' };
    });
  };
  const webPreferences = { partition: PARTITION, sandbox: true, contextIsolation: true, nodeIntegration: false, webviewTag: false };

  // A shell page over the whole window that holds its focus: the version block, the welcome.
  // `gone(c)` when the window closes under it; `off()` when it is taken down first.
  function cover(win, url, from, gone) {
    const view = new ctx.WebContentsView({ webPreferences });
    const c = {
      view, win,
      fit: () => { if (!win.isDestroyed()) { const [width, height] = win.getContentSize(); view.setBounds({ x: 0, y: 0, width, height }); } },
      focus: () => view.webContents.focus(),
      off: () => { win.removeListener('resize', c.fit); win.removeListener('focus', c.focus); },
      show: () => { win.contentView.addChildView(view); c.fit(); view.setVisible(true); c.focus(); },
    };
    own(view.webContents, from);
    win.on('resize', c.fit);
    win.on('focus', c.focus);
    win.once('closed', () => {
      try { view.webContents.close(); } catch { /* already gone */ }
      gone(c);
    });
    view.webContents.loadURL(url).catch(() => {});
    return c;
  }

  function welcome() {
    const win = live(ctx.win);
    if (!win) return;
    if (!hello || hello.win !== win) {
      hello = cover(win, welcomeUrl({ dark: paint.isDark(ctx), palette: paint.palette(ctx), appVersion: ctx.appVersion }), 'welcome', (c) => { if (hello === c) hello = null; });
    }
    hello.show();
  }

  function choose() {
    if (row.locked) return tell(server.LOCKED).then(() => ({ ok: false, error: server.LOCKED }));
    // No server yet: the welcome is the chooser, and nothing opens over it.
    if (server.needsServer(row)) {
      ctx.showWindow();
      welcome();
      return { ok: true };
    }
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
    const defaultHost = row.defaultOrigin ? new URL(row.defaultOrigin).host : '';
    mine.loadURL(chooserUrl({ dark, palette: paint.palette(ctx), defaultName: server.nameOf(row.defaultOrigin), defaultHost, own: current })).catch(() => {});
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
  // its `cover`. Above the strip and the cloud view, every time either comes back; it holds the
  // focus, and the window's own page under it is inert (lib/cloudview-paint.js).
  const blockDownload = (facts) => versiongate.downloadUrl(row.releasesBase, facts.version, platformKey());
  let blocked = null;
  let wall = null;
  let checks = 0; // only the latest check's answer counts
  const under = paint.underneath();
  const wallUrl = () => versiongate.blockUrl({
    ask: ASK, kind: blocked.kind, dark: paint.isDark(ctx), palette: paint.palette(ctx),
    name: server.nameOf(row.origin), host: row.host, origin: row.origin, locked: row.locked,
    appVersion: ctx.appVersion, serverVersion: blocked.facts.version, minAppVersion: blocked.facts.min_app_version, canDownload: !!blockDownload(blocked.facts),
  });
  function raise() {
    const win = live(ctx.win);
    if (!blocked || !win) return;
    if (!wall || wall.win !== win) {
      wall = cover(win, wallUrl(), 'chooser', (c) => { if (wall === c) wall = null; });
      under.still(win.webContents); // once per wall: each call inserts its no-drag sheet again
    }
    wall.show();
  }
  function lift() {
    blocked = null;
    onBlock(false);
    const c = wall;
    wall = null;
    under.again();
    if (!c) return;
    c.off();
    if (live(c.win)) c.win.contentView.removeChildView(c.view);
    try { c.view.webContents.close(); } catch { /* already gone */ }
  }
  async function check(fresh = false) {
    if (!row.origin) return 'ok'; // no server: nothing to agree with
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
    onBlock(true);
    if (changed && wall) wall.view.webContents.loadURL(wallUrl()).catch(() => {});
    raise();
    return kind;
  }
  async function recheck() {
    if ((await check(true)) !== 'ok' && wall) wall.view.webContents.executeJavaScript(`still(${JSON.stringify(`Still on ${blocked.facts.version}.`)})`, true).catch(() => {});
  }

  return { switchTo, link, choose, gate, check: () => check(), welcome };
}

module.exports = { install, answer, typed, chooserUrl, stripUrl, welcomeUrl, ASK, SETUP_URL, STRIP, QUIET_MS, LINK_COOLDOWN_MS, QUIET_MAX };
