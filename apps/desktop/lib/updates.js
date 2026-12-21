// The two background update channels — a newer signed UI bundle (OTA, applies
// in-session on the next full page load) and a newer signed SHELL (detected, then
// downloaded and verified in the background; Update installs it — lib/shell-install.js —
// or, when it cannot, opens the download page). Split out of main.js (docs/CONTRIBUTING.md §3b).
//
// The two pieces of MUTABLE state they produce live HERE, with the code that
// writes them, and are read back through accessors. That is deliberate: a
// re-export of `let availableShellUpdate` would give main.js its own frozen copy
// of the boot-time null, so the tray and the get-shell-update IPC would keep
// reporting "no update" forever while this module knew better
// (docs/CONTRIBUTING.md §3b — "a late-bound view fixes READS, not WRITES").
//
// NO ELECTRON — like every other module in lib/. `app.isPackaged`, the app
// version and the `Notification` class all arrive through `ctx`, the same
// injection `Supervisor({ spawnFn: spawn })` already uses, so this file stays
// requirable under a plain `node --test`.
//
// `ctx` is the host context main.js builds: { packaged, appVersion, uiCacheDir,
// shellContractVersion, shellUiVersion, uiManifestUrl, shellManifestUrl, lane (the build's: a
// manifest stamped for another is refused), server (lib/server.js's row),
// Notification, log, send, refreshTray, openDownloadPage, win }, and the two hooks the cloud
// view's update strip sets (lib/updatestrip.js): onShellUpdate(update), onServerVersion(facts).
const fs = require('fs');
const childProcess = require('child_process');
const { promisify } = require('util');
const macInstall = require('./mac-install');
const ota = require('./ota');
const shellInstall = require('./shell-install');
const { platformKey } = require('./releases');
const shellUpdate = require('./shell-update');
const server = require('./server');

// A newer signed shell version detected ({ version, ready }) or null. `ready`: its installer
// is downloaded and verified, so Update installs it. Surfaced as an in-app "Update" button,
// tray item and notification.
let availableShellUpdate = null;

// A newer UI bundle staged by the background OTA check ({ version }) or null.
// Surfaced as an in-app "Reload" banner; clicking Reload does a renderer
// location.reload() which re-hits GET / and serves the hot-swapped bundle
// (Part 1). Unlike the shell channel this applies IN-SESSION — no relaunch.
let stagedUiUpdate = null;

function shellUpdateAvailable() {
  return availableShellUpdate;
}

function uiUpdateStaged() {
  return stagedUiUpdate;
}

// Background OTA check — downloads a newer compatible UI bundle into the cache
// for the NEXT launch. Disabled by default: a no-op unless VARIC_UI_MANIFEST_URL
// is set (so the shipped app behaves exactly as today). Never blocks launch,
// never throws — checkAndDownload swallows all errors and returns a reason.
// The feed for one channel: the chosen server's, packaged — no variable repoints a shipped app's
// updates; from source, only the variable, so dev stays inert unless it is set.
function feedUrl(ctx, envName, own, env = process.env) {
  return ctx.packaged ? own : env[envName] || undefined;
}

function scheduleOtaCheck(ctx) {
  const manifestUrl = feedUrl(ctx, 'VARIC_UI_MANIFEST_URL', ctx.uiManifestUrl);
  if (!manifestUrl) return;
  setImmediate(() => {
    ota
      .checkAndDownload({
        manifestUrl,
        cacheDir: ctx.uiCacheDir,
        shellContractVersion: ctx.shellContractVersion,
        currentVersion: ctx.shellUiVersion,
        lane: ctx.lane,
        fetchFn: (...a) => fetch(...a),
      })
      .then((r) => {
        // Same-session apply: a freshly-staged bundle is served on the next full
        // page load. Surface an in-app "Reload" banner instead of waiting for a
        // relaunch — mirror surfaceShellUpdate (module state + PUSH; renderer also
        // PULLs via get-ui-update to cover a mount-after-detection race).
        if (r.updated) {
          stagedUiUpdate = { version: r.version };
          ctx.send('ui-update-ready', stagedUiUpdate);
        }
        ctx.log({ stream: 'stdout', line: `ota: ${r.updated ? 'updated to ' + r.version : 'no update (' + r.reason + ')'}` });
      })
      .catch((e) => ctx.log({ stream: 'stderr', line: `ota: check failed ${e && e.message}` }));
  });
}

// Surface a detected newer shell version: refresh the tray, PUSH to the renderer
// (robust to async React load — also pull-able via the get-shell-update IPC), and
// (once) notify. Clicking any of them installs the update (installShellUpdate).
function surfaceShellUpdate(ctx, update, notify) {
  if (!update) return;
  const ready = !!update.ready;
  if (availableShellUpdate && availableShellUpdate.version === update.version && !!availableShellUpdate.ready === ready) return;
  notify = notify && !availableShellUpdate;
  availableShellUpdate = { version: update.version, ready };
  ctx.refreshTray();
  const win = ctx.win;
  if (win && !win.isDestroyed()) win.webContents.send('shell-update-available', availableShellUpdate);
  if (ctx.onShellUpdate) ctx.onShellUpdate(availableShellUpdate); // the cloud view's strip (lib/updatestrip.js)
  if (notify && ctx.Notification.isSupported()) {
    const n = new ctx.Notification({ title: `varic v${update.version} available`, body: 'A new version is ready — click to update.' });
    n.on('click', () => installShellUpdate(ctx));
    n.show();
  }
}

// Background SHELL self-update CHECK — same packaged-only gating as the UI OTA.
// Asks the signed manifest whether a strictly-newer version is offered for this
// platform and no newer than the server, surfaces an in-app "Update" button + tray
// item + notification, then downloads and verifies the installer so Update installs
// it at once. Never blocks launch, never throws.
//
// AGAIN WHILE OPEN: a server deployed while the app runs must be seen without a relaunch
// (owner, 2026-12-17). The first call arms a re-check every RECHECK_MS (unref'd), and window
// focus checks too (`shellUpdateOnFocus`, at most once a FOCUS_GAP_MS); never two at once.
// Each reads the server's version FRESH — the cap and a company server's feed follow it —
// with or without a feed (from source, no variable: the version alone, no manifest).
// Nothing installs on its own: only a press on Update does.
const RECHECK_MS = 10 * 60 * 1000;
const FOCUS_GAP_MS = 60 * 1000;
const rechecks = new WeakMap(); // per app ctx: { running, last, timer }

function scheduleShellUpdateCheck(ctx) {
  if (!rechecks.has(ctx)) {
    const timer = setInterval(() => recheckShellUpdate(ctx), RECHECK_MS);
    timer.unref();
    rechecks.set(ctx, { running: null, last: 0, timer });
    dropInstalled(ctx); // once: it re-hashes the staged installer
  }
  setImmediate(() => recheckShellUpdate(ctx));
}

/** A check now, unless one is running or the last began under `minGap` ms ago. */
function recheckShellUpdate(ctx, { minGap = 0, now = Date.now() } = {}) {
  const r = rechecks.get(ctx);
  if (!r || r.running || now - r.last < minGap) return r ? r.running : null;
  r.last = now;
  r.running = checkShellUpdate(ctx).finally(() => { r.running = null; });
  return r.running;
}

const shellUpdateOnFocus = (ctx, now = Date.now()) => recheckShellUpdate(ctx, { minGap: FOCUS_GAP_MS, now });

// The server's version, asked again past what this launch remembered (lib/server.js `known`,
// which the 'server-version' channel answers from). What moved is PUSHED to the page (its chip,
// About, the behind strip) — unreachable included, so "offline" clears when the server answers
// again on the same version — and a version to the shell's own strip (`ctx.onServerVersion`).
// Reads that overlap (a re-check, a cloud view opening) share one request: no stale answer last.
const SERVER_VERSION_CHANNEL = 'server-version-changed';
const toldVersion = new WeakMap();
const reading = new WeakMap();
function readServerVersion(ctx) {
  if (reading.has(ctx)) return reading.get(ctx);
  const p = server.version(ctx.apiUrl, (...a) => fetch(...a), { fresh: true }).then((facts) => {
    const now = facts.version || null;
    if (toldVersion.has(ctx) && toldVersion.get(ctx) === now) return facts;
    toldVersion.set(ctx, now);
    ctx.send(SERVER_VERSION_CHANNEL, facts);
    if (now && ctx.onServerVersion) ctx.onServerVersion(facts);
    return facts;
  }).finally(() => reading.delete(ctx));
  reading.set(ctx, p);
  return p;
}

function checkShellUpdate(ctx) {
  const manifestUrl = feedUrl(ctx, 'VARIC_SHELL_MANIFEST_URL', ctx.shellManifestUrl);
  // Never past the server's own version: an unknown one (offline, an older server) sets no cap.
  return readServerVersion(ctx)
    .then((facts) => {
      if (!manifestUrl) return { available: false, reason: 'no update feed' };
      // Packaged: the chosen server's feed, which for a company server is Varic's release of
      // exactly that server's version (server.shellFeed); none while that version is unknown.
      const url = ctx.packaged && ctx.server ? server.shellFeed(ctx.server, facts.version) : manifestUrl;
      if (!url) return { available: false, reason: 'server version unknown' };
      return shellUpdate.checkShellUpdateAvailable({
        manifestUrl: url,
        shellContractVersion: ctx.shellContractVersion,
        currentVersion: ctx.appVersion,
        serverVersion: facts.version || null,
        pubKeyPath: shellUpdate.DEFAULT_PUBKEY_PATH,
        lane: ctx.lane,
        fetchFn: (...a) => fetch(...a),
      }).then((r) => ({ ...r, manifestUrl: url, serverVersion: facts.version || null }));
    })
    .then((r) => {
      ctx.log({ stream: 'stdout', line: `shell-update: ${r.available ? 'available ' + r.version : 'no update (' + r.reason + ')'}` });
      if (!r.available) return;
      // Already downloaded (a re-check of the same version): it stays ready, and there is
      // nothing to fetch or re-hash. Else download and verify it now, so Update installs at once.
      const ready = !!availableShellUpdate && availableShellUpdate.version === r.version && availableShellUpdate.ready;
      surfaceShellUpdate(ctx, { version: r.version, ready }, true);
      if (!ctx.shellCacheDir || ready) return;
      return shellUpdate
        .checkForShellUpdate({
          manifestUrl: r.manifestUrl,
          shellContractVersion: ctx.shellContractVersion,
          currentVersion: ctx.appVersion,
          serverVersion: r.serverVersion,
          pubKeyPath: shellUpdate.DEFAULT_PUBKEY_PATH,
          cacheDir: ctx.shellCacheDir,
          lane: ctx.lane,
          fetchFn: (...a) => fetch(...a),
        })
        .then((d) => {
          ctx.log({ stream: 'stdout', line: `shell-update: ${d.updated ? 'downloaded ' + d.version : 'download: ' + d.reason}` });
          const staged = shellUpdate.readStagedUpdate({ cacheDir: ctx.shellCacheDir });
          if (staged && staged.version === r.version) surfaceShellUpdate(ctx, { version: r.version, ready: true }, false);
        });
    })
    .catch((e) => ctx.log({ stream: 'stderr', line: `shell-update: check failed ${e && e.message}` }));
}

// A downloaded update this app already runs (or passed): its installer is dead weight.
function dropInstalled(ctx, fsImpl = fs) {
  if (!ctx.shellCacheDir) return;
  const staged = shellUpdate.readStagedUpdate({ cacheDir: ctx.shellCacheDir, fsImpl });
  if (!staged || ota.compareVersions(staged.version, ctx.appVersion) > 0) return;
  try { fsImpl.rmSync(ctx.shellCacheDir, { recursive: true, force: true }); } catch { /* next launch */ }
}

// Update pressed (the header button, the tray, the notification, the banner): install the
// downloaded update, or open the download page when there is none or it cannot install here.
// A second press while the first is still preparing (mounting, verifying, copying) joins it,
// and once a press has quit the app every later press does too: quitting is async
// (before-quit stops the backend), so the window and tray stay live a while.
const STUCK_QUIT_MS = 10 * 60 * 1000;
const installing = new WeakMap(); // per app ctx, so one app's press never joins another's
function installShellUpdate(ctx, deps = {}) {
  if (installing.has(ctx)) return installing.get(ctx);
  let quitting = false;
  const quit = () => { quitting = true; ctx.quitApp(); };
  // A quit that never completes (teardown stuck) must not leave Update dead for good.
  const p = installNow(ctx, deps, quit).finally(() => {
    if (!quitting) installing.delete(ctx);
    else setTimeout(() => installing.delete(ctx), STUCK_QUIT_MS).unref();
  });
  installing.set(ctx, p);
  return p;
}

function notifyInstalling(ctx, version) {
  if (!ctx.Notification || !ctx.Notification.isSupported()) return;
  new ctx.Notification({ title: `Installing varic v${version}`, body: 'Checking and copying it takes about a minute.' }).show();
}

/** Shown when macOS could not swap the app in place and the disk image opened instead. */
function dragToApplications(name) {
  return {
    type: 'info',
    buttons: ['OK'],
    message: `Drag ${name} to Applications to finish the update`,
    detail: `In the window that opened, drag ${name} onto Applications and choose Replace. Then open ${name} from Applications. ${name} closes now so the copy can go through.`,
  };
}

function explainDragToApplications(ctx) {
  if (!ctx.dialog) return undefined;
  const opts = dragToApplications(ctx.productName || 'Varic');
  const win = ctx.getWin && ctx.getWin();
  return win ? ctx.dialog.showMessageBox(win, opts) : ctx.dialog.showMessageBox(opts);
}

async function installNow(ctx, deps, quit) {
  const staged = ctx.shellCacheDir ? shellUpdate.readStagedUpdate({ cacheDir: ctx.shellCacheDir }) : null;
  const spawn = deps.spawn || childProcess.spawn;
  const r = await shellInstall.installStaged({
    staged,
    platform: deps.platform || platformKey(),
    env: deps.env || process.env,
    spawn,
    openPath: (p) => ctx.shell.openPath(p),
    relaunch: ctx.relaunchAs,
    quit,
    inPlace: (dmg) => macInstall.installInPlace({
      dmg,
      packaged: ctx.packaged,
      execPath: deps.execPath || process.execPath,
      pid: process.pid,
      execFile: deps.execFile || promisify(childProcess.execFile),
      spawn,
      quit,
      log: (line) => ctx.log({ stream: 'stderr', line }),
      onStart: () => notifyInstalling(ctx, staged.version),
    }),
    explain: () => explainDragToApplications(ctx),
    log: (line) => ctx.log({ stream: 'stderr', line }),
  });
  ctx.log({ stream: r.ok ? 'stdout' : 'stderr', line: `shell-update: install ${r.ok ? 'started (' + r.how + ')' : 'not possible (' + r.reason + '), opening the download page'}` });
  if (!r.ok) ctx.openDownloadPage();
  return r;
}

module.exports = {
  installShellUpdate,
  dragToApplications,
  dropInstalled,
  shellUpdateAvailable,
  uiUpdateStaged,
  scheduleOtaCheck,
  surfaceShellUpdate,
  scheduleShellUpdateCheck,
  shellUpdateOnFocus,
  readServerVersion,
  feedUrl,
  RECHECK_MS,
  FOCUS_GAP_MS,
  SERVER_VERSION_CHANNEL,
};
