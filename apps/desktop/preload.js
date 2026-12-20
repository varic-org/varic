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
  // After the page creates a personal workspace: main starts the process its agents run in.
  workspaceCreated: () => ipcRenderer.invoke('workspace-created'),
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
  // The team server's workspaces (lib/workspaces.js): { origin, host, locked, state, ever,
  // email, workspaces: [{ id, name, slug, active, invited }] }. This computer's the page reads itself.
  teamWorkspaces: () => ipcRenderer.invoke('team-workspaces'),
  // Make a team workspace active on its server and show its page over this one. Resolves { ok, error? }.
  openTeamWorkspace: (id) => ipcRenderer.invoke('open-team-workspace', { id }),
  // Show the team server's own page at `path` (a path on that server, never an address) over
  // this page, in this window. Resolves { ok, error? }.
  openCloud: (path) => ipcRenderer.invoke('open-cloud', { path }),
  // Sign out of the team server. This computer's page stays.
  cloudSignOut: () => ipcRenderer.invoke('cloud-sign-out'),
  // The team page went away, or its sign-in may have changed: ask `teamWorkspaces` again.
  onCloudChanged: (cb) => {
    const handler = () => cb();
    ipcRenderer.on('cloud-changed', handler);
    return () => ipcRenderer.removeListener('cloud-changed', handler);
  },
  // The workspace menu over a team page (lib/workspacemenu.js), which is this page in a view of its
  // own: opened under the button at `{ x, y, w, h }`, and done, with the page of this computer's to
  // put in front when one was chosen.
  onWorkspaceMenu: (cb) => {
    const handler = (_e, at) => cb(at);
    ipcRenderer.on('workspace-menu', handler);
    return () => ipcRenderer.removeListener('workspace-menu', handler);
  },
  workspaceMenuDone: (path) => ipcRenderer.invoke('workspace-menu-done', { path }),
  getConfig: () => ipcRenderer.invoke('get-config'),
  // What this computer remembers of the invitations to bring a team; read back with getConfig.
  saveTeamNudge: (state) => ipcRenderer.invoke('save-team-nudge', state),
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
  // `workspaceName` (from the New workspace page, '' before one is typed): once the change is
  // confirmed and the app is back, that page opens again with it. Resolves { ok, error? }.
  chooseServer: ({ workspaceName } = {}) => ipcRenderer.invoke('choose-server', { workspaceName }),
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
