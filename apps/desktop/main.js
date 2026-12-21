// Electron main process — THIN. All real logic lives in lib/* (unit-tested).
// Here we only wire Electron APIs (dialog, safeStorage, ipcMain, app lifecycle)
// to those modules and own the child processes via the Supervisor.
//
// WHAT STAYS HERE, and why (docs/CONTRIBUTING.md §3b):
//
// 1. MODULE-SCOPE ORDER, because nothing checks it. Everything below runs
//    top-to-bottom during `require('main.js')`: the userData redirect must land
//    before any path derives from it, and all 30 `ipcMain` registrations must
//    land before `app.whenReady()` opens a window that can call them. Moving a
//    function BODY into a sibling is free; moving a top-level STATEMENT is not.
// 2. The state this file writes — `win`, `supervisor`, `runtime`, `lastSnapshot`,
//    `hostToken`, `isQuitting`. Siblings read them back through ctx getters,
//    because a late-bound view fixes READS, not WRITES.
// 3. EVERY `ipcMain.handle` / `ipcMain.on` registration. A dropped IPC channel is
//    the one failure mode here that nothing catches: no type checks a channel
//    name, apps/desktop is outside BOTH ESLint's scope and `npm run typecheck`,
//    and the app still boots — one button in the renderer just stops working.
//    All 30 in one greppable block is what makes that diffable.
//
// Handler BODIES live in the lib/ipc-*.js siblings and lib/backend/django.js (the backend:
// its start, its children, its page); the tray/menus in lib/menus.js.
const { app, BrowserWindow, Menu, Tray, Notification, WebContentsView, dialog, ipcMain, nativeImage, nativeTheme, safeStorage, session, shell } = require('electron');
const { spawn } = require('child_process');
const path = require('path');
const crypto = require('crypto');

const { freePort } = require('./lib/ports');
const devdata = require('./lib/devdata');
const cfg = require('./lib/config');
const cloudgate = require('./lib/cloudgate');
const { Supervisor, quitOnSignals } = require('./lib/supervisor');
const logfile = require('./lib/logfile');
const { resolveLlmSource } = require('./lib/llmsource');
const buildconfig = require('./lib/buildconfig');
const { identityFor } = require('./lib/environments');
const server = require('./lib/server');
const { readManaged, UNREADABLE } = require('./lib/server-mdm');
const { fromAppPage } = require('./lib/sender');
const theme = require('./lib/theme');
const updates = require('./lib/updates');
const menus = require('./lib/menus');
const webui = require('./lib/webui');
const windowLifecycle = require('./lib/window');
const backend = require('./lib/backend/django');
const hostctx = require('./lib/hostctx');
const connect = require('./lib/ipc-connect');
const logsIpc = require('./lib/ipc-logs');
const projectsIpc = require('./lib/ipc-projects');
const runnerIpc = require('./lib/ipc-runner');
const hostedIpc = require('./lib/ipc-hosted');
const deeplink = require('./lib/deeplink');
const linuxdesktop = require('./lib/linuxdesktop');
const externalurl = require('./lib/externalurl');
const githubfinish = require('./lib/githubfinish');
const cloudview = require('./lib/cloudview');
const front = require('./lib/front');
const workspaces = require('./lib/workspaces');
const workspacemenu = require('./lib/workspacemenu');
const serverchoose = require('./lib/serverchoose');
const updatestrip = require('./lib/updatestrip');

// The shell's contract number: what the signed update manifests are compared with. OTA
// refuses a UI bundle whose contract_version exceeds it; the shell channel refuses one below
// it (lib/ota.js, lib/shell-update.js).
// It has NO twin in the Python: the server ships inside the same .dmg, built from the same
// commit, so there is nothing separate for it to disagree with. Bump it with a shell release
// whose UI an older shell must not load, together with infra/scripts/release-ui.mjs.
// (infra/scripts/release.sh and release-ui.mjs both GREP this line out of this
// file — keep the declaration here, and keep it a plain `const … = <int>;`.)
const SHELL_CONTRACT_VERSION = 24;

// The UI version shipped inside this shell (the bundled frontend/dist baseline).
// OTA only installs bundles strictly newer than this (or the active cached one).
const SHELL_UI_VERSION = app.getVersion();

// The build's default server (lib/environments.js). The server this launch uses is
// `SERVER`, below: its API, its signed OTA manifests (packaged only; ota.js and
// shell-update.js verify them against the pinned key) and its download page are ONE row,
// so the app can never talk to one server and update from another.
const LANE = buildconfig.resolveLane({ packaged: app.isPackaged });
// The lane's own app (lib/environments.js): its URL scheme, and the VARIC_TAG its runners inherit
// from this process.env so Varic UAT's scratch paths never meet Varic's. A source run keeps its own.
const IDENTITY = identityFor(app.isPackaged ? LANE.env : null);
if (app.isPackaged) process.env.VARIC_TAG = IDENTITY.tag;

// --- locations -------------------------------------------------------------
// Dev isolation: `npm run dev` must NEVER share state with the installed app.
// Both resolve the same userData ('varic-desktop'), so a dev branch's newer
// migrations would move the real app's DB forward, and two processes would contend
// on one database. ALL durable state is redirected to this run's own profile
// (lib/devdata.js: `-backend` packaged, `-dev-backend` from source) BEFORE anything
// derives from userData.
//
// THE SECOND REASON the dir is configurable: requestSingleInstanceLock() (lib/deeplink.js,
// just below) is keyed on the userData DIR, so two checkouts sharing one dir are ONE
// instance to Electron and the second app.quit()s before drawing a window.
// VARIC_DEV_DATA_SUFFIX gives each worktree its own dir, hence its own lock — read
// lib/devdata.js before changing any of this; it holds the rule and the sharp edges.
//
// This runs AFTER the requires above, which is why no lib/* module may derive a
// path from userData at import time — they take an `appDir` argument instead.
// A bare THROW here is not loud: Electron's uncaught-exception handler opens a modal and
// HANGS (measured — a bad suffix left the process up forever with no window). Print, exit.
//
// The redirect is two steps. First the BASE dir, the userData the single-instance lock is
// taken on (one app per install, whichever server) and where server.json lives; then, past the
// lock, the chosen server's own profile (lib/server.js, lib/devdata.js `serverDir`).
let BASE_DIR = null;
let SERVER = null;
// The MDM read never takes startup down: a source it cannot read is UNREADABLE, which
// lib/server.js treats as a broken policy — locked, on no server.
let MANAGED = UNREADABLE;
try { MANAGED = readManaged({ bundleId: buildconfig.readAppId() }); } catch (e) { console.warn(`server: managed setting not read: ${e.message}`); }
try {
  BASE_DIR = devdata.applyDevProfile({ app, env: process.env });
  SERVER = server.resolve({ baseDir: BASE_DIR, fallback: LANE, managed: MANAGED, packaged: app.isPackaged, log: console.warn });
  if (SERVER.via === 'mdm' && SERVER.origin) server.recordUsed(BASE_DIR, SERVER.origin);
} catch (e) {
  console.error(`\u2717 varic: ${e.message}`);
  app.exit(1);
}
// --- varic:// deep links ----------------------------------------------------
// The web hand-off (/open fires `varic://open?…` at this process). Bodies + the security
// boundary are in lib/deeplink.js. MUST STAY AT MODULE SCOPE, above `app.whenReady()`:
// macOS delivers a cold start's url through open-url, which fires before ready.
// A Linux AppImage has no desktop entry until it writes one, and so nothing to hand a link to.
linuxdesktop.register({ packaged: app.isPackaged, identity: IDENTITY, iconFrom: path.join(process.resourcesPath || '', 'assets', 'icon.png') });
const deepLinks = deeplink.installDeepLinks({
  app,
  argv: process.argv,
  execPath: process.execPath,
  defaultApp: process.defaultApp,
  resolve: path.resolve,
  scheme: IDENTITY.scheme,
  // A link naming a hosted project opens it on the team page; the rest is this computer's.
  navigate: (dest) => {
    const team = cloud.route(dest);
    if (team !== null) return team;
    if (dest !== '/' && cloud.contents()) cloud.dismiss(); // the local page is what the link is for
    return webui.navigateInApp(ctx, dest);
  },
  // `varic://connect`: asked natively at once (lib/serverchoose.js).
  connect: (raw, workspace) => { servers.link(raw, workspace).catch((e) => forwardLog({ stream: 'stderr', line: `server: connect link failed (${e && e.message})` })); },
  // `varic://github`: GitHub's answer, finished on this app's own sign-in (lib/githubfinish.js).
  github: (answer) => { finishGithub(answer).catch((e) => forwardLog({ stream: 'stderr', line: `github connect: ${e && e.message}` })); },
  showWindow: () => showWindow(),
});
if (!deepLinks.isPrimary) app.quit();

// The chosen server's own profile (its cookies, sign-in note, UI cache, logs), and this
// computer's own data (the local backend's database, sealed install secret, config), which
// belongs to no server.
const APP_DIR = devdata.useServerProfile(app, devdata.serverDir(BASE_DIR, SERVER.origin));
const PERSONAL_DIR = devdata.personalDir(BASE_DIR);
// OTA web-UI bundle cache (active.json + ui/<version>/). Separate from app data.
const UI_CACHE_DIR = path.join(APP_DIR, 'ui');

let win = null;
let isQuitting = false;
let lastSnapshot = { orchestrator: { status: 'down' }, runners: {} };
let supervisor = null;
let runtime = { port: null, token: null, baseUrl: null };
// Per-spawn secret the app proves itself to its own server with (lib/backend/session.js).
// Lives ONLY here in the main process — never in `runtime` (which is returned to the
// renderer wholesale via start-services), never on disk.
let hostToken = null;

// Body in lib/window.js (the 500-line ceiling); the WRITE to `win` stays here, and
// `isQuitting` is passed as a reader because the flag flips long after this call.
function createWindow() {
  win = windowLifecycle.createWindow(ctx, {
    isQuitting: () => isQuitting,
    // This computer's page always loads; the server's goes over it when it was in front last.
    onReady: () => { startServices().then((res) => { if (res.ok) showLocal(); }); },
  });
  servers.check().catch((e) => forwardLog({ stream: 'stderr', line: `server: version check failed (${e && e.message})` }));
  if (!server.hasResume(BASE_DIR)) Promise.resolve(teams.reopen()).catch((e) => forwardLog({ stream: 'stderr', line: `team page: not reopened (${e && e.message})` }));
  // The parked deep link's ONLY delivery point: a link can arrive before there is any page
  // to send anywhere.
  // Attached HERE rather than inside lib/window.js: that module builds a window and knows
  // nothing about varic:// links, and handing it a drain callback would couple the two for
  // one listener. `onReady` has already fired by now, but it only KICKS OFF the async boot —
  // the page load it leads to is still ahead of us, so the listener is in place in time.
  win.webContents.on('did-finish-load', () => deepLinks.drain());
}

// Bring the window forward — recreate it if it was destroyed. startServices is
// idempotent, so recreating after a real-close-less teardown is safe.
function showWindow() {
  if (!win || win.isDestroyed()) {
    createWindow();
    return;
  }
  win.show();
  win.focus();
}

// Real quit: stop the supervisor (all runners in reverse order, then the server)
// then exit. before-quit owns the teardown; we just flip the flag and trigger it.
function quitApp() {
  isQuitting = true;
  app.quit();
}

function send(channel, payload) {
  if (win && !win.isDestroyed()) win.webContents.send(channel, payload);
}

// Single sink for log entries — body in lib/logfile.js, beside the append it wraps.
const forwardLog = (entry) => logfile.forwardLog(entry, { resolveLlmSource, send });

// --- the host context handed to every lib/ipc-*.js sibling -----------------
// Built in lib/hostctx.js, which holds WHY the five readers below become getters
// and why the Electron surface is injected. This STATEMENT stays here, in this
// position: the siblings registered below close over `ctx`.
// `appRoot` is this file's __dirname — siblings resolving a bundled asset (tray
// icon, hoisted vite binary) take it from here rather than counting '..' out of lib/.
const ctx = hostctx.makeHostContext({
  appRoot: __dirname,
  appDir: APP_DIR,
  dataDir: PERSONAL_DIR,
  uiCacheDir: UI_CACHE_DIR,
  shellCacheDir: path.join(APP_DIR, 'shell-update'),
  shellContractVersion: SHELL_CONTRACT_VERSION,
  shellUiVersion: SHELL_UI_VERSION,
  uiManifestUrl: SERVER.uiManifestUrl,
  shellManifestUrl: SERVER.shellManifestUrl,
  lane: LANE.env, // update manifests name the lane they were published for; only this one is taken
  downloadPageUrl: SERVER.downloadPageUrl,
  apiUrl: SERVER.apiUrl,
  server: SERVER,
  serverError: SERVER.error || null, // an unusable managed server: the sentence the window shows
  // For the server's env alone (lib/backend/launch.js); never process.env, never the renderer.
  // The token is the build's default server's, and goes to that server only.
  voiceToken: buildconfig.resolveVoiceToken(),
  voiceTokenOrigin: SERVER.defaultOrigin,
  packaged: app.isPackaged,
  appVersion: app.getVersion(),
  productName: IDENTITY.productName,
  safeStorage, dialog, shell, session, Notification, BrowserWindow, WebContentsView, Menu, Tray, nativeImage, nativeTheme,
  log: forwardLog, send, showWindow, quitApp,
  relaunchAs: (execPath) => app.relaunch({ execPath }),
  getWin: () => win,
  getSupervisor: () => supervisor,
  getRuntime: () => runtime,
  getHostToken: () => hostToken,
  getLastSnapshot: () => lastSnapshot,
});
ctx.installShellUpdate = () => updates.installShellUpdate(ctx);

// ===========================================================================
// IPC SURFACE — every channel the renderer can reach, in one block.
//
// 41 channels: 40 `handle` (two inside lib/cloudview.js — 'open-cloud', 'cloud-sign-out' — and two
// inside lib/workspaces.js — 'team-workspaces', 'open-team-workspace') + 1 `on`. The page reaches
// the backend over HTTP for everything else, and no project secret is
// stored in this process. The bodies live in lib/; what is load-bearing HERE is the channel
// NAME (test/main_surface.test.js holds this list and preload.js together). Nothing checks these strings — not the linter (apps/desktop is
// outside ESLint's scope), not a type, not a test — so a registration that quietly disappears
// surfaces as one dead button in the UI. Keep them greppable, and diff the list on every change.
// ===========================================================================

// --- IPC: connect flow -----------------------------------------------------
// Synchronous on purpose, and the only sendSync in the bridge: preload reads this
// BEFORE the page's scripts run so the first paint is already the right palette.
// An async read would land a frame or two later and show as a flash of the other
// theme on every launch.
ipcMain.on('get-palette-sync', (e) => { e.returnValue = theme.readTheme(PERSONAL_DIR); });

ipcMain.handle('pick-folder', () => projectsIpc.pickFolder(ctx));
ipcMain.handle('set-project-token', (_e, args) => backend.ipc.setProjectToken(ctx, args));

// Subscription connect (Claude setup-token). The CREATE-time variant parks its capture in a
// MAIN-process slot that add-project drains — the credential is never returned to the renderer.
ipcMain.handle('generate-subscription-token-pending', () => connect.generateSubscriptionTokenPending(ctx));
ipcMain.handle('cancel-pending-token', () => connect.cancelPendingToken());
ipcMain.handle('generate-subscription-token', (_e, args) => backend.ipc.generateSubscriptionToken(ctx, args));
ipcMain.handle('cancel-subscription-token', (_e, args) => backend.ipc.cancelSubscriptionToken(ctx, args));
ipcMain.handle('generate-workspace-subscription-token', (_e, args) => backend.ipc.generateWorkspaceSubscriptionToken(ctx, args));
ipcMain.handle('cancel-workspace-subscription-token', (_e, args) => backend.ipc.cancelWorkspaceSubscriptionToken(ctx, args));

// Open an external URL in the user's browser (e.g. the cloud api-key console).
ipcMain.handle('open-external', (_e, { url } = {}) => externalurl.openExternalUrl(url, shell.openExternal));
// Reveal an agent's working folder. Directories only: openPath on a file would run it.
ipcMain.handle('open-folder', (_e, { path: dir } = {}) => projectsIpc.openFolder(dir, shell.openPath));

// A team workspace is the hosted server's own page, in a view over this window ('open-cloud',
// 'cloud-sign-out'); the switcher's team workspaces ('team-workspaces', 'open-team-workspace').
const strip = updatestrip.install(ctx); // the update notice docked under a team page
const menu = workspacemenu.install(ctx, ipcMain, { home: () => cloud.doorHome(), dismiss: () => cloud.dismiss(), focus: () => cloud.focus() });
ctx.menuContents = menu.contents;
const cloud = cloudview.install(ctx, ipcMain, { onGate: (up, cloud) => servers.gate(up, cloud), strip, menu });
const teams = workspaces.install(ctx, ipcMain, { cloud });
const finishGithub = githubfinish.install({
  server: cloud.server, contents: () => cloud.contents(), openExternal: shell.openExternal, showWindow, log: forwardLog,
  warn: (message, detail) => dialog.showMessageBox(win, { type: 'warning', message, detail }),
});
const showLocal = () => { backend.loadUi(ctx, { path: server.takeResume(BASE_DIR) }); cloud.warm(); };
// What View → Back / Reload / Toggle DevTools act on: whichever page is in front.
ctx.visibleContents = () => cloud.contents() || (win && !win.isDestroyed() ? win.webContents : null);

// `hadTeam`: signed in to this server before, known without asking it.
ipcMain.handle('get-config', async () => ({ ...cfg.loadConfig(PERSONAL_DIR), hadTeam: cloudgate.everSignedIn(APP_DIR) }));

// The installed shell version (the bundled server+runner+UI all ship at this one
// version — see shell-update.js). Surfaced in the UI so the user can see what they're on.
ipcMain.handle('app-version', () => app.getVersion());

// --- IPC: which server (lib/server.js) ---------------------------------------
// This launch's server, the ones this computer has used, that server's own version, a switch
// to one of those or Forget (hidden, data kept), and the chooser for any other (lib/serverchoose.js; also the app menu's
// "Change server…"). A NATIVE confirm, then the choice is written and the app relaunches,
// dropping every link held for this server. Both answer the app's own page only (lib/sender.js).
ipcMain.handle('server', () => server.describe(SERVER));
ipcMain.handle('servers', () => server.list(BASE_DIR, SERVER));
ipcMain.handle('server-version', () => server.version(SERVER.origin));
const servers = serverchoose.install(ctx, {
  baseDir: BASE_DIR, row: SERVER, onBlock: (up) => strip.block(up), personal: () => cloud.dismiss(), land: teams.land,
  landNext: (origin, workspace) => front.write(devdata.serverDir(BASE_DIR, origin), { cloud: true, workspace }),
  relaunch: () => { deepLinks.dropHeld(); app.relaunch({ args: server.relaunchArgs(process.argv) }); quitApp(); },
});
ctx.chooseServer = () => servers.choose();
const fromAppWindow = fromAppPage(ctx);
ipcMain.handle('switch-server', (e, args) => (fromAppWindow(e) ? servers.switchTo(args && args.origin) : { ok: false, error: 'Not allowed.' }));
ipcMain.handle('choose-server', (e, args) => (fromAppWindow(e) ? servers.choose(args) : { ok: false, error: 'Not allowed.' }));
ipcMain.handle('forget-server', (e, args) => (fromAppWindow(e) ? server.forget(BASE_DIR, SERVER, args && args.origin) : { ok: false, error: 'Not allowed.' }));
// Download a server Varic runs for a connection (MongoDB's), on its first save (lib/ipc-hosted.js).
ipcMain.handle('install-hosted', (e, args) => (fromAppWindow(e) ? hostedIpc.installHosted(ctx, args) : { ok: false, reason: 'Not allowed.' }));

// --- IPC: shell update redirect --------------------------------------------
// The renderer PULLS on mount (handles the case where the React app loads after
// the update was detected); updates.surfaceShellUpdate also PUSHES via
// 'shell-update-available'.
ipcMain.handle('get-shell-update', () => updates.shellUpdateAvailable());
ipcMain.handle('open-download-page', () => shell.openExternal(SERVER.downloadPageUrl));
ipcMain.handle('install-shell-update', () => ctx.installShellUpdate());

// Same-session UI OTA: the renderer PULLS on mount (covers the case where the
// bundle was staged before React loaded); updates.scheduleOtaCheck also PUSHES via
// 'ui-update-ready'. No reload IPC — the renderer calls location.reload() itself.
ipcMain.handle('get-ui-update', () => updates.uiUpdateStaged());

// --- IPC: supervision ------------------------------------------------------
// These four stay INLINE: they are the writers of `supervisor` / `runtime` /
// `lastSnapshot`, and that state must travel with the code that mutates it.
ipcMain.handle('start', async () => {
  const res = await startServices();
  if (res.ok) showLocal();
  return res;
});

ipcMain.handle('stop', async () => {
  backend.cancelStart(); // a start still preparing has no supervisor to stop
  if (!supervisor) return { ok: true };
  await supervisor.stop();
  supervisor = null;
  runtime = { port: null, token: null, baseUrl: null };
  lastSnapshot = { orchestrator: { status: 'down' }, runners: {} };
  menus.refreshTray(ctx);
  send('status', lastSnapshot);
  return { ok: true };
});

// Full rebuild (not supervisor.restart) so a toggled `debug` config value takes
// effect: tear the supervisor down, then startServices re-reads config and rebuilds
// every spawn spec. freePort picks a new port, so reload the web UI afterwards.
ipcMain.handle('restart', async () => {
  if (supervisor) {
    await supervisor.stop();
    supervisor = null;
    runtime = { port: null, token: null, baseUrl: null };
  }
  const res = await startServices();
  if (res.ok) showLocal();
  return { ok: true };
});

ipcMain.handle('status', async () =>
  supervisor ? supervisor.snapshot() : { orchestrator: { status: 'down' }, runners: {} }
);

// --- IPC: debug observability ---------------------------------------------
// Backfill the in-memory log tail (enriched { source, stream, line, ts }) for the
// debug panel. Empty when no supervisor is running. The supervisor ring stores raw
// child lines, so the '[llm] ' re-sourcing applies here too (parity with forwardLog).
ipcMain.handle('recent-logs', () =>
  supervisor ? supervisor.recentLogs().map(resolveLlmSource) : []
);

// Persist the debug toggle. Takes effect on the NEXT (re)start — startServices/restart
// re-reads config and threads it into the runners' spawn specs (VARIC_DEBUG=1). Returns { ok } regardless so the UI can show "restart to apply".
ipcMain.handle('set-debug', (_e, enabled) => {
  cfg.setDebug(PERSONAL_DIR, !!enabled);
  return { ok: true };
});

ipcMain.handle('save-team-nudge', (_e, state) => { cfg.setTeamNudge(PERSONAL_DIR, state); return { ok: true }; });
ipcMain.handle('reveal-log-file', () => logsIpc.revealLogFile(ctx));
ipcMain.handle('get-log-bundle', () => logsIpc.getLogBundle());

// --- IPC: per-project runner lifecycle -------------------------------------
// For the in-app Runner panel. action ∈ start|stop|restart, scoped to ONE project's
// runner child (not the global start/stop/restart). Body in lib/ipc-runner.js; the
// `lastSnapshot` WRITE and the tray/status fan-out it drives stay here.
ipcMain.handle('runner-control', async (_e, args) => {
  const res = await runnerIpc.runnerControl(ctx, args);
  if (!res.ok) return res;
  lastSnapshot = res.snapshot;
  menus.refreshTray(ctx);
  send('status', res.snapshot);
  return res;
});

// --- IPC: add a project ----------------------------------------------------
ipcMain.handle('pick-project-folder', () => projectsIpc.pickProjectFolder(ctx));
ipcMain.handle('init-git-repo', (_e, folderPath) => projectsIpc.initGitRepo(ctx, folderPath));
ipcMain.handle('add-project', (_e, args) => backend.ipc.addProject(ctx, args));
// The page deleted a project over HTTP, and its runner is still this app's child.
ipcMain.handle('project-deleted', (_e, args) => backend.ipc.projectDeleted(ctx, args));
// The page created a personal workspace over HTTP: start its box agent.
ipcMain.handle('workspace-created', () => backend.ipc.workspaceCreated(ctx));

// --- supervision -----------------------------------------------------------
// Spawn the server under the supervisor (its runners follow in afterStart). Idempotent: a
// no-op if already running. Returns the runtime descriptor or an {ok:false} error.
async function startServices() {
  if (supervisor) return { ok: true, ...runtime };

  // The install secret, the database migration and the update checks (lib/backend/django.js).
  const prep = await backend.prepare(ctx);
  if (!prep.ok) return prep;

  // Minted fresh each start and never persisted: it is only meaningful to this process
  // pair, so a leaked old value is worthless. Minted BEFORE buildSpecs, which reads it back
  // through ctx.hostToken — the server must be handed THIS start's token, not the previous one.
  hostToken = crypto.randomBytes(32).toString('hex');
  const port = await freePort();

  const { serverSpec, runnerSpecs } = backend.buildSpecs(ctx, { port });

  supervisor = new Supervisor({ serverSpec, runnerSpecs, spawnFn: spawn });
  supervisor.on('log', forwardLog);
  supervisor.on('status', (snap) => {
    lastSnapshot = snap;
    menus.refreshTray(ctx);
    send('status', snap);
  });
  supervisor.start();
  lastSnapshot = supervisor.snapshot();
  menus.refreshTray(ctx);

  // `token` stays null: auth is per-project (each runner's own token) and the page is signed
  // in by cookie. The web UI talks to the server on 127.0.0.1 directly.
  runtime = { port, token: null, baseUrl: `http://127.0.0.1:${port}` };
  backend.afterStart(ctx).catch(() => {}); // runners + box agent, once the server answers
  return { ok: true, ...runtime };
}

// --- lifecycle: clean shutdown of children on quit -------------------------
// Real quit only: tear down the supervisor (all runners in reverse order, then the
// server) before exiting. The close-to-tray handler already guards normal window
// closes, so reaching here means an actual quit was requested.
app.on('before-quit', async (e) => {
  isQuitting = true; // let the window's close handler stop guarding
  backend.cancelStart();
  if (supervisor) {
    e.preventDefault();
    await supervisor.stop();
    supervisor = null;
    app.quit();
  }
});

quitOnSignals(quitApp); // kill <pid> / Ctrl+C tear down like Cmd+Q, never orphaning children

app.whenReady().then(() => {
  // A second instance has already called app.quit(); ready can still fire before the
  // process goes, and opening a window here would flash a duplicate app at the user.
  if (!deepLinks.isPrimary) return;
  logfile.init(APP_DIR); // open the on-disk log before anything starts emitting
  forwardLog({ stream: 'stdout', line: `server: ${SERVER.origin || 'none'} (${server.needsServer(SERVER) ? 'no team server yet' : SERVER.via}${SERVER.locked ? ', managed' : ''}), data in ${PERSONAL_DIR}` });
  menus.installAppMenu(ctx); // View → Toggle DevTools works when packaged
  menus.createTray(ctx);
  createWindow();
  deepLinks.ready(); // a `varic://connect` that came before there was a window to ask over
});

// Menu-bar app: closing every window must NOT quit, even on non-mac. The app
// lives in the tray and keeps supervising until the user explicitly quits.
app.on('window-all-closed', () => {
  // intentionally no app.quit() — tray keeps the process (and runners) alive.
});

app.on('activate', () => {
  // Dock click / reopen: surface the window, recreating it if it was destroyed.
  showWindow();
});
