// CHANGING SERVER, the shell's half: the chooser ("Where is your Varic?"), the way to it on the
// team sign-in screen, and the `varic://connect` link. What a change MEANS — what may be connected to,
// the native confirm, server.json, the relaunch — is lib/server.js's; this is only how it is asked.
//
// SHELL-DRAWN, NOT THE APP'S PAGE. The chooser must work over the hosted sign-in, which is a
// remote site — so it is a `data:` page of the shell's own in a small window of its own, like
// lib/cloudview-paint.js's failure page. It has NO
// bridge: no preload, no IPC channel. It asks by navigating to `ASK`, which the shell catches in
// will-navigate and never loads, and is answered with `executeJavaScript`.
//
// BACK AND THE STRIP, ON THE SIGN-IN SCREEN: while the team page is at the hosted sign-in (`gate`)
// the shell lays two views of its own above the cloud view: Back, top left, to the page underneath,
// and the strip along the bottom, which server and the way to another. A managed server has no
// strip, always Back. The hosted page cannot reach either.
//
// THE LINK FROM THE WEB: any page can fire `varic://connect`, so a dialog it caused and that was
// answered without a switch (Cancel, or a refusal) silences every link for LINK_COOLDOWN_MS and
// that server for QUIET_MS. Every server dialog — link, chooser, the page's switch — is one at a time (`serial`).
//
// THE VERSION BLOCK (`check`, at each window): an app and server that cannot work together
// (lib/versiongate.js) get a shell page over the team page, signed in or not, in a view of
// its own above everything else — the server's own page is the thing it cannot vouch for. This
// computer's page needs no server and is never blocked: the block has a way back to it.
//
// Electron-free: `BrowserWindow`, `WebContentsView`, `dialog` and `shell` arrive on ctx.
const server = require('./server');
const { parse } = require('./cloudroutes');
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
const BACK = { left: 16, top: 44, width: 88, height: 36 }; // under macOS's window buttons
const CSP = "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'\">";
const FONT = 'font:14px/1.45 -apple-system,system-ui,sans-serif';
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

/** The strip under the team sign-in: which server, and the way to another. See-through. */
function stripUrl({ dark, palette = null, host }) {
  const c = colours(dark, palette);
  const html = `<!doctype html><meta charset="utf-8">${CSP}<style>
html,body{margin:0;height:100%;background:transparent}
body{display:flex;align-items:center;justify-content:center;gap:6px;font:12px/1 -apple-system,system-ui,sans-serif;color:${c.muted};-webkit-user-select:none}
a{color:${c.fg};text-decoration:underline;text-underline-offset:2px}
</style><body>${host ? `<span>${escapeHtml(host)}</span><span>·</span>` : ''}<a href="${ASK}?open=1">Change server</a></body>`;
  return `data:text/html;charset=utf-8,${encodeURIComponent(html)}`;
}

/** Back, over the team sign-in. See-through around the button. */
function backUrl({ dark, palette = null }) {
  const c = colours(dark, palette);
  const html = `<!doctype html><meta charset="utf-8">${CSP}<style>
html,body{margin:0;height:100%;background:transparent}
body{display:flex;align-items:center;-webkit-user-select:none}
a{display:flex;align-items:center;gap:6px;padding:7px 12px 7px 9px;border-radius:8px;font:600 13px/1.2 -apple-system,system-ui,sans-serif;color:${c.fg};background:${c.fill};text-decoration:none;cursor:pointer}
a:focus-visible{outline:2px solid ${accent(dark, palette).bg};outline-offset:-2px}
</style><body><a href="${ASK}?personal=1" role="button"><span aria-hidden="true">←</span>Back</a></body>`;
  return `data:text/html;charset=utf-8,${encodeURIComponent(html)}`;
}

/**
 * What a shell page asked (`url`, under ASK), answered. `c`: `row`, `run` (lib/server.js
 * `serial`), `say(fn, text)` into the chooser's page, `choose()`, `close()` the chooser,
 * `showWindow()`, `connect(origin)` (lib/server.js `connectTo`, the chooser's way), the
 * block's `download()` and `recheck()`, and Back's `personal()`.
 */
async function answer(url, c) {
  const q = new URL(url).searchParams;
  if (q.has('cancel')) return void c.close();
  if (q.has('open')) return void c.choose();
  if (q.has('personal')) return void c.personal();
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
 *   link(raw, ws)     a `varic://connect` link's server, as it came, and the workspace it names:
 *                     that server's side comes to the front, now or (`landNext`) after the restart;
 *   choose(args)      open the chooser (menu, sign-in strip, 'choose-server'). `workspaceName`: asked
 *                     from the New workspace page, which the app reopens with it after the change;
 *   gate(up, cloud)   lib/cloudview.js `onGate`: true at the team sign-in, Back and the strip;
 *                     'back' at a signed-in page with no exit of its own, Back alone. `cloud`: a
 *                     team page is in front, which is when the version block shows;
 *   check()           at each window: whether this app and its server disagree.
 * `row` is this launch's server (lib/server.js `resolve`); `relaunch()` restarts the app.
 * `onBlock(up)`: the version block went up or came down (lib/updatestrip.js hides under it).
 * `land(ws)`: the current server's side in front (lib/workspaces.js). `landNext(origin, ws)`: the
 * same, noted for the launch on `origin`.
 * `personal()`: Back (lib/cloudview.js `dismiss`).
 */
function install(ctx, { baseDir, row, relaunch, run = server.serial(), fetchFn, now = Date.now, onBlock = () => {}, personal = () => {}, land = () => {}, landNext = () => {} }) {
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
  async function link(raw, workspace = null) {
    const key = keyOf(raw);
    if (run.busy() || calmUntil > now() || (quiet.get(key) || 0) > now()) return null;
    // Ask first: nothing is sent to a server a web page named until the person says Connect.
    return run(async () => {
      const next = () => { landNext(server.validOrigin(raw, { local: row.local }), workspace); relaunch(); };
      const res = await server.connectTo(raw, deps(live(ctx.win), 'connect', { askFirst: true, relaunch: next }));
      if (res.current) {
        ctx.showWindow();
        await land(workspace);
        calmUntil = now() + LINK_COOLDOWN_MS; // no dialog was asked: a page cannot keep doing it
      }
      if (res.ok) return res;
      if (res.error) await tell(res.error);
      hush(key);
      return res;
    });
  }

  let chooser = null;
  let resume; // the open chooser's `workspaceName`
  // The chooser is the one page answered in words (the strip and the block ask nothing that is).
  const asked = (url) => {
    const mine = chooser;
    const page = () => live(chooser);
    return answer(url, {
      row, run, choose,
      say: (fn, text) => { const p = page(); if (p) p.webContents.executeJavaScript(`${fn}(${JSON.stringify(text)})`, true).catch(() => {}); },
      showWindow: () => ctx.showWindow(),
      download: () => { const url = blocked && blockDownload(blocked.facts); return url ? openExternalUrl(url, ctx.shell.openExternal) : null; },
      recheck,
      close: () => { if (live(chooser)) chooser.close(); },
      personal,
      // Closed (Cancel, Escape, the window) while checking: the connect ends there, no dialog.
      connect: (origin) => server.connectTo(origin, deps(mine, 'chooser', { resume, wanted: () => !!live(mine) && chooser === mine })),
    });
  };
  // A shell page asking (ASK) is answered; anything else it tries to load is not.
  const own = (wc) => {
    const ask = (url) => asked(url).catch((e) => ctx.log({ stream: 'stderr', line: `server chooser: ${e && e.message}` }));
    wc.on('will-navigate', (event, url) => {
      event.preventDefault();
      if (url.startsWith(ASK)) ask(url);
    });
    // Cmd- or middle-click on a link asks for a new window: the same as a click.
    wc.setWindowOpenHandler(({ url }) => {
      if (/^\?(open|personal)=/.test(String(url).startsWith(ASK) ? String(url).slice(ASK.length) : '')) ask(String(url));
      return { action: 'deny' };
    });
  };
  const webPreferences = { partition: PARTITION, sandbox: true, contextIsolation: true, nodeIntegration: false, webviewTag: false };

  // A shell page over the whole window that holds its focus: the version block.
  // `gone(c)` when the window closes under it; `off()` when it is taken down first.
  function cover(win, url, gone) {
    const view = new ctx.WebContentsView({ webPreferences });
    const c = {
      view, win,
      fit: () => { if (!win.isDestroyed()) { const [width, height] = win.getContentSize(); view.setBounds({ x: 0, y: 0, width, height }); } },
      focus: () => view.webContents.focus(),
      off: () => { win.removeListener('resize', c.fit); win.removeListener('focus', c.focus); },
      show: () => { win.contentView.addChildView(view); c.fit(); view.setVisible(true); c.focus(); },
    };
    own(view.webContents);
    win.on('resize', c.fit);
    win.on('focus', c.focus);
    win.once('closed', () => {
      try { view.webContents.close(); } catch { /* already gone */ }
      gone(c);
    });
    view.webContents.loadURL(url).catch(() => {});
    return c;
  }

  function choose({ workspaceName } = {}) {
    if (row.locked) return tell(server.LOCKED).then(() => ({ ok: false, error: server.LOCKED }));
    const name = workspaceName === undefined ? undefined : server.workspaceName(workspaceName);
    if (name === null) return { ok: false, error: 'That is not a workspace name.' };
    if (live(chooser)) { chooser.focus(); return { ok: true }; }
    ctx.showWindow();
    const parent = live(ctx.win);
    const dark = paint.isDark(ctx);
    resume = name;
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

  // A small see-through page of the shell's own laid over the window at `place(width, height)`.
  function dock(pageUrl, place) {
    let view = null;
    let on = null;
    const fit = () => { const win = live(on); if (view && win) view.setBounds(place(...win.getContentSize())); };
    return {
      hide: () => { if (view) view.setVisible(false); },
      show(win) {
        if (!view || on !== win) {
          const v = new ctx.WebContentsView({ webPreferences });
          view = v;
          on = win;
          v.setBackgroundColor(paint.TRANSPARENT);
          own(v.webContents);
          win.on('resize', fit);
          win.once('closed', () => {
            try { v.webContents.close(); } catch { /* already gone */ }
            if (view === v) { view = null; on = null; }
          });
          v.webContents.loadURL(pageUrl({ dark: paint.isDark(ctx), palette: paint.palette(ctx), host: row.host })).catch(() => {});
        }
        win.contentView.addChildView(view); // again: on top of whatever was added since (the cloud view)
        fit();
        view.setVisible(true);
      },
    };
  }
  const back = dock(backUrl, () => ({ x: BACK.left, y: BACK.top, width: BACK.width, height: BACK.height }));
  const strip = dock(stripUrl, (width, height) => {
    const w = Math.min(STRIP.width, width);
    return { x: Math.round((width - w) / 2), y: height - STRIP.height - STRIP.bottom, width: w, height: STRIP.height };
  });
  // Every page lib/cloudview.js shows says so here, up or down: the block goes back on top.
  function gate(up, cloud = false) {
    const win = live(ctx.win);
    inFront = cloud;
    if (up && win) back.show(win); else back.hide();
    if (up === true && win && !row.locked) strip.show(win); else strip.hide();
    if (cloud) raise(); else lower();
  }

  // The version block: `blocked` is this launch's verdict and facts while they disagree; `wall`
  // its `cover`. Above the strip and the cloud view, every time either comes back; it holds the
  // focus, and the window's own page under it is inert (lib/cloudview-paint.js).
  const blockDownload = (facts) => versiongate.downloadUrl(row.releasesBase, facts.version, platformKey());
  let inFront = false; // a team page is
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
    if (!blocked || !win || !inFront) return;
    if (!wall || wall.win !== win) {
      wall = cover(win, wallUrl(), (c) => { if (wall === c) wall = null; });
      under.still(win.webContents); // once per wall: each call inserts its no-drag sheet again
    }
    wall.show();
  }
  function lift() {
    blocked = null;
    onBlock(false);
    lower();
  }
  function lower() {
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

  return { switchTo, link, choose, gate, check: () => check() };
}

module.exports = { install, answer, typed, chooserUrl, stripUrl, backUrl, ASK, STRIP, BACK, QUIET_MS, LINK_COOLDOWN_MS, QUIET_MAX };
