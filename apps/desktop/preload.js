// Bridge — exposes a minimal, explicit IPC surface to the renderer. No Node in
// the renderer (contextIsolation on); the renderer only sees these methods.
//
// The page reaches the backend over HTTP, same origin, for everything that is not here:
// no project secret is stored in this process.
const { contextBridge, ipcRenderer } = require('electron');

const api = {
  // The page keys "am I inside the desktop app's own stack" on this value.
  backend: 'django',
  pickFolder: () => ipcRenderer.invoke('pick-folder'),
  // Open the native picker + validate (git repo) on selection — no create.
  pickProjectFolder: () => ipcRenderer.invoke('pick-project-folder'),
  // Init a git repo in an already-picked non-repo folder (init + empty commit).
  initGitRepo: (path) => ipcRenderer.invoke('init-git-repo', path),
  addProject: (payload) => ipcRenderer.invoke('add-project', payload),
  // After the page's DELETE of a project is confirmed: main stops that project's runner, once
  // the server no longer lists the project.
  projectDeleted: (projectId) => ipcRenderer.invoke('project-deleted', { projectId }),
  setProjectToken: (projectId, oauth_token) =>
    ipcRenderer.invoke('set-project-token', { projectId, oauth_token }),
  // One-click generate — runs `claude setup-token` (browser OAuth) and stores the result.
  // Resolves { ok } | { ok:false, error }. Cancel aborts an in-flight run.
  generateSubscriptionToken: (projectId) =>
    ipcRenderer.invoke('generate-subscription-token', { projectId }),
  cancelSubscriptionToken: (projectId) =>
    ipcRenderer.invoke('cancel-subscription-token', { projectId }),
  // The same for the workspace — just me, on this computer: MAIN stores it in the workspace's
  // keys here. Never the token back.
  generateWorkspaceSubscriptionToken: (workspaceId) =>
    ipcRenderer.invoke('generate-workspace-subscription-token', { workspaceId }),
  cancelWorkspaceSubscriptionToken: (workspaceId) =>
    ipcRenderer.invoke('cancel-workspace-subscription-token', { workspaceId }),
  // CREATE-time generate — captures a token into a MAIN pending slot (NO projectId yet, NO
  // token returned to the renderer). add-project stores it on the new project.
  // cancelPendingToken aborts + drops the slot (modal cancel).
  generateSubscriptionTokenPending: () =>
    ipcRenderer.invoke('generate-subscription-token-pending'),
  cancelPendingToken: () => ipcRenderer.invoke('cancel-pending-token'),
  openExternal: (url) => ipcRenderer.invoke('open-external', { url }),
  openFolder: (path) => ipcRenderer.invoke('open-folder', { path }),
  // Cloud projects (lib/cloudview.js). The hosted server's project rows, fetched by MAIN with
  // the hosted sign-in: { signedIn, projects, error? }. No cookie or token crosses.
  cloudProjects: () => ipcRenderer.invoke('cloud-projects'),
  // One hosted read by KIND ('projects' | 'agents' | 'aiKeys' | 'endpoint' | 'workspace' |
  // 'conversations' | 'messages' with a chat `id` | 'endpointRun' with a run `id` and `after`,
  // lib/cloudread.js): MAIN builds the GET from its own table. Resolves { signedIn, rows? |
  // data?, error?, at? } — `at`: offline, the team's last answer and when it was given.
  cloudRead: (kind, id, after) => ipcRenderer.invoke('cloud-read', { kind, id, after }),
  // Show the hosted server's own UI at `path` (a path on that server, never an address) over
  // this page, in this window. It goes away by itself when the hosted page reaches its
  // project list. Resolves { ok, error? }.
  openCloud: (path) => ipcRenderer.invoke('open-cloud', { path }),
  // Change a cloud project where it lives (lib/cloudwrite.js): { action: 'rename', id, name }
  // or { action: 'delete', id }; the team's keys and model server (lib/cloudkeys.js). MAIN
  // builds and sends the request. Resolves { ok, error?, data? }.
  cloudProjectWrite: (change) => ipcRenderer.invoke('cloud-project-write', change),
  // Who is signed in to the hosted server: { email, name, workspace } or null. No token.
  cloudAccount: () => ipcRenderer.invoke('cloud-account'),
  // Log out of the hosted server. The window goes back to its sign-in page.
  cloudSignOut: () => ipcRenderer.invoke('cloud-sign-out'),
  // The cloud view went away, or its sign-in may have changed: ask `cloudProjects` again.
  onCloudChanged: (cb) => {
    const handler = () => cb();
    ipcRenderer.on('cloud-changed', handler);
    return () => ipcRenderer.removeListener('cloud-changed', handler);
  },
  getConfig: () => ipcRenderer.invoke('get-config'),
  appVersion: () => ipcRenderer.invoke('app-version'),
  // The Varic server this app talks to (lib/server.js): { origin, host, locked } — origin null until one is connected.
  server: () => ipcRenderer.invoke('server'),
  // The servers this computer has used: [{ origin, host, current, isDefault, at }], current first.
  servers: () => ipcRenderer.invoke('servers'),
  // That server's own version facts (lib/server.js `version`) or { offline: true }.
  serverVersion: () => ipcRenderer.invoke('server-version'),
  // …PUSHED whenever a fresh read finds it moved (lib/updates.js). Returns an unsubscribe fn.
  onServerVersion: (cb) => {
    const handler = (_e, facts) => cb(facts);
    ipcRenderer.on('server-version-changed', handler);
    return () => ipcRenderer.removeListener('server-version-changed', handler);
  },
  // Switch to one of `servers()`: MAIN asks natively, then relaunches. Resolves { ok, canceled?, error? }.
  switchServer: (origin) => ipcRenderer.invoke('switch-server', { origin }),
  // Open the chooser ("Where is your Varic?") for any other server: a window of MAIN's own.
  chooseServer: () => ipcRenderer.invoke('choose-server'),
  // Hide one of `servers()` from the list; its data stays on this computer. Resolves { ok, error? }.
  forgetServer: (origin) => ipcRenderer.invoke('forget-server', { origin }),
  // Download the server Varic runs for a connection ('mongodb'), once. Resolves { ok, reason }.
  installHosted: (id) => ipcRenderer.invoke('install-hosted', { id }),
  start: () => ipcRenderer.invoke('start'),
  stop: () => ipcRenderer.invoke('stop'),
  restart: () => ipcRenderer.invoke('restart'),
  status: () => ipcRenderer.invoke('status'),
  // Debug observability: backfill the in-memory tail + persist the debug toggle +
  // reveal the on-disk log file in the OS file manager.
  recentLogs: () => ipcRenderer.invoke('recent-logs'),
  setDebug: (enabled) => ipcRenderer.invoke('set-debug', enabled),
  revealLogFile: () => ipcRenderer.invoke('reveal-log-file'),
  // Gzip+base64 the on-disk log bundle for the feedback "Attach app logs" flow.
  getLogBundle: () => ipcRenderer.invoke('get-log-bundle'),
  // Per-project runner lifecycle for the in-app Runner panel (start|stop|restart).
  runnerControl: (projectId, action) => ipcRenderer.invoke('runner-control', { projectId, action }),
  // onLog/onStatus RETURN an unsubscribe fn so a remounting renderer (Debug panel,
  // Runner panel switching projects) doesn't leak listeners across React remounts.
  onLog: (cb) => {
    const handler = (_e, entry) => cb(entry);
    ipcRenderer.on('log', handler);
    return () => ipcRenderer.removeListener('log', handler);
  },
  onStatus: (cb) => {
    const handler = (_e, snap) => cb(snap);
    ipcRenderer.on('status', handler);
    return () => ipcRenderer.removeListener('status', handler);
  },
  getShellUpdate: () => ipcRenderer.invoke('get-shell-update'),
  // Returns an unsubscribe fn like every other on*: the header that calls it mounts per page.
  onShellUpdate: (cb) => {
    const handler = (_e, info) => cb(info);
    ipcRenderer.on('shell-update-available', handler);
    return () => ipcRenderer.removeListener('shell-update-available', handler);
  },
  openDownloadPage: () => ipcRenderer.invoke('open-download-page'),
  // Update pressed: install the downloaded update, or open the download page when it cannot.
  installShellUpdate: () => ipcRenderer.invoke('install-shell-update'),
  // Same-session UI OTA. getUiUpdate PULLS the staged version (mount-after-detect
  // race); onUiUpdate subscribes to the push and RETURNS an unsubscribe fn (like
  // onLog/onStatus) so a remounting banner doesn't leak listeners.
  getUiUpdate: () => ipcRenderer.invoke('get-ui-update'),
  onUiUpdate: (cb) => {
    const handler = (_e, info) => cb(info);
    ipcRenderer.on('ui-update-ready', handler);
    return () => ipcRenderer.removeListener('ui-update-ready', handler);
  },
};

contextBridge.exposeInMainWorld('varic', api);

// ---------------------------------------------------------------------------
// Colour theme (the choice is desktop only).
//
// Applied HERE rather than in the React app, and that is the point: apps/frontend
// has no way to choose, so varic.ai on the web keeps exactly one palette — the
// default, Iris, which its index.html carries as a static `data-palette` on <html>.
// The design system reads that attribute; this stamps the stored choice over it.
//
// sendSync, deliberately: preload runs after the document exists but before the
// page's own scripts, so stamping the attribute here means the very first paint is
// already correct. An async read would repaint a frame later and flash.
function applyPalette(palette) {
  // `typeof` rather than a truthiness check: preload is loaded directly by the
  // bridge tests, where there is no DOM at all and a bare `document` reference
  // would throw a ReferenceError before any assertion ran.
  if (!palette || typeof document === 'undefined' || !document.documentElement) return;
  document.documentElement.setAttribute('data-palette', palette);
}

try {
  const stored = ipcRenderer.sendSync('get-palette-sync');
  // Preload runs after `document` exists but NOT necessarily after the parser has
  // created <html>, so documentElement can still be null here — in which case
  // applyPalette returns silently and the stored choice is simply lost until the
  // next menu click. (The same assumption, made for the title-bar attribute,
  // shipped a feature that did nothing at all.) Apply now when we can, and defer
  // when we cannot; DOMContentLoaded still lands well before React paints, so
  // neither path flashes the other palette.
  if (typeof document !== 'undefined' && !document.documentElement) {
    document.addEventListener('DOMContentLoaded', () => applyPalette(stored), { once: true });
  } else {
    applyPalette(stored);
  }
} catch {
  // An older main process without the handler: nothing is stamped, the page keeps
  // its own default palette, app boots normally. Never let a colour preference
  // break the shell.
}

// The View → Colour Theme menu pushes here. No reload: every colour in the app
// resolves through CSS custom properties, so the attribute flip repaints live.
ipcRenderer.on('palette', (_e, palette) => applyPalette(palette));
