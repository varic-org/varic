/// <reference types="vite/client" />

// Build-time app version injected by vite.config.js (define). The desktop runtime
// window.varic.appVersion() overrides it with the actual installed shell version.
declare const __APP_VERSION__: string

// A single captured log line surfaced to the Debug panel. `source` is
// 'backend' | 'runner:<id>' | absent (render as 'system'); `stream` is
// 'stdout' | 'stderr'; `ts` is epoch-ms. Entries may be missing source/ts.
interface LogEntry {
  source?: string
  stream?: 'stdout' | 'stderr' | string
  line: string
  ts?: number
}

// Live supervisor snapshot (desktop). runners is keyed by projectId (string keys
// in JS), each child status ∈ down|starting|up|exited. Mirrors supervisor.snapshot().
interface RunnerChildState {
  status: string
  exitCode?: number | null
  // The signal that killed the process, when it exited via signal (exitCode null).
  // Lets the panel tell a crash (e.g. SIGSEGV) from an intentional SIGTERM stop.
  exitSignal?: string | null
}
interface RunnerSnapshot {
  // The backend server. The key keeps its old name on both sides (apps/desktop supervisor).
  orchestrator: RunnerChildState
  runners: Record<string, RunnerChildState>
}
// The Debug panel's status strip consumes the same shape under a clearer name.
type StatusSnapshot = RunnerSnapshot

// What a credential-capturing bridge method resolves to. `live` is ABSENT on a peer that
// never told us — which is NOT the same as false, and must be read with `live === false`,
// never `!live`. Mirrored (structurally, not imported — this file is ambient) by
// CredentialPushResult in src/components/credentialLive.ts, which owns the reason → copy mapping.
interface CredentialPushResult {
  ok: boolean
  error?: string
  live?: boolean
  // The VENDOR's verdict, from the probe MAIN runs after a confirmed push. A separate
  // fact from `live` and read the same way: `valid === false` is a refusal, ABSENT is
  // "we could not ask" (timeout, non-auth failure), and neither is `!valid`.
  valid?: boolean
  reason?: 'needs_restart' | 'refused' | 'rejected'
}

// Electron preload bridge (desktop app only). Absent in a plain browser.
interface VaricBridge {
  // The backend the shell started: the app's own. The shell seals no project secret — the
  // backend keeps every one, over HTTP — so the bridge has no channel for one.
  backend: 'django'
  pickFolder: () => Promise<unknown>
  // Installed shell version (the bundled backend+runner+UI all ship at this one version).
  appVersion: () => Promise<string>
  // The Varic server this app talks to, the ones this computer has used, that server's own
  // version, and a switch to one of those (the shell asks natively, then relaunches). Absent on
  // a shell older than this page.
  server?: () => Promise<import('./utils/serverLabel').ShellServer>
  servers?: () => Promise<import('./utils/serverLabel').ShellServerRow[]>
  serverVersion?: () => Promise<import('./utils/serverLabel').ServerVersion>
  // …pushed whenever the shell's re-check finds it moved (a server deployed while the app is open).
  onServerVersion?: (cb: (v: import('./utils/serverLabel').ServerVersion) => void) => () => void
  switchServer?: (origin: string) => Promise<{ ok: boolean; canceled?: boolean; current?: boolean; error?: string }>
  // Open the shell's server chooser (any server, not only ones used before).
  chooseServer?: () => Promise<{ ok: boolean; error?: string }>
  // Hide a server used before from `servers()`; its data stays on this computer.
  forgetServer?: (origin: string) => Promise<{ ok: boolean; error?: string }>
  // Download a server Varic runs for a connection ('mongodb'), once (desktop lib/hosted.js).
  installHosted?: (id: string) => Promise<{ ok: boolean; reason: string }>
  // Live process supervision (desktop Runner panel + Debug panel).
  status: () => Promise<RunnerSnapshot>
  // onStatus/onLog return an unsubscribe fn (call it in effect cleanup).
  onStatus: (cb: (snap: RunnerSnapshot) => void) => () => void
  onLog: (cb: (entry: LogEntry) => void) => () => void
  // Per-project runner lifecycle (start|stop|restart) over the supervised child.
  runnerControl: (projectId: number, action: 'start' | 'stop' | 'restart') =>
    Promise<{ ok: boolean; error?: string; snapshot?: RunnerSnapshot }>
  // 5e: open the native folder picker + validate it's a git repo, WITHOUT creating.
  pickProjectFolder: () =>
    Promise<{ canceled?: boolean; path?: string; isGitRepo?: boolean }>
  // Init a git repo in an already-picked non-repo folder (init + one empty commit).
  initGitRepo: (path: string) =>
    Promise<{ ok: boolean; error?: string; isGitRepo?: boolean }>
  // `workspace_id`: the Claude sign-in parked in the shell is stored for that workspace (just
  // me, on this computer) instead of on the new project (R616).
  addProject: (payload: { name: string; harness_id?: string; intelligence_level?: string; anthropic_key?: string; model_access?: string; oauth_token?: string; folderPath?: string; app_env?: Record<string, string>; provider_keys?: Record<string, string>; rulebook_enabled?: boolean; setup_enabled?: boolean; workspace_id?: number }) =>
    Promise<{ ok: boolean; canceled?: boolean; error?: string; warning?: string; warning_kind?: 'credential' | 'runner'; project?: { id: number } }>
  // Claude SUBSCRIPTION token (local projects), handed to the backend.
  setProjectToken: (projectId: number, oauth_token: string) =>
    Promise<CredentialPushResult>
  // After a confirmed DELETE, the shell stops the runner it started for that project.
  projectDeleted: (projectId: number) => Promise<unknown>
  // Cloud projects, in the same window (utils/cloudProjects.ts). The shell reads the hosted
  // server's project list with the sign-in it holds — rows are that server's own, ids
  // included, so they are never mixed into the local id space.
  cloudProjects: () => Promise<{
    signedIn: boolean
    projects: import('./services/devtoolsService').Project[]
    error?: string
  }>
  // One hosted read by kind (apps/desktop/lib/cloudread.js): the shell builds the GET on the
  // active hosted workspace. `id` names a chat ('messages') or a Test server run
  // ('endpointRun', with `after`, the rows after it). Rows for a list, data for one record; no
  // cookie or token. `at`: offline, the team's last answer and when. Absent on a shell older
  // than contract 20; 'endpoint' and 'endpointRun' need 21, 'teamHarnesses' 22. 'slack' (the
  // Cloud Slack connection's status) answers an error on an older shell: the page says so.
  // 'serverNetwork' (Settings › About, admins): an error on an older shell or for a non-admin.
  // 'naming' (Settings › Branches & PRs) needs 23; `workspace.role` is the person's there.
  cloudRead?: (kind: 'projects' | 'agents' | 'aiKeys' | 'endpoint' | 'endpointRun' | 'teamHarnesses' | 'workspace' | 'conversations' | 'messages' | 'slack' | 'serverNetwork' | 'naming',
    id?: string, after?: number) => Promise<{
    signedIn: boolean
    rows?: unknown[]
    data?: unknown
    error?: string
    at?: string
    /** The hosted workspace the team's rows are of (aiKeys, endpoint). */
    workspace?: { id: number; name: string; role?: string }
  }>
  // Who the app is signed in to the Varic server as (utils/cloudAccount.ts), or null when the
  // server cannot be asked. Three strings; the sign-in itself never leaves the shell.
  cloudAccount: () => Promise<import('./utils/cloudAccount').CloudAccount | null>
  // Log out of the Varic server. The shell puts its sign-in page over the whole window.
  cloudSignOut: () => Promise<{ ok: boolean; error?: string }>
  // Swap this window's content to the hosted site at `path`. The shell holds the address.
  openCloud: (path: string) => Promise<{ ok: boolean; error?: string }>
  // A change on the Varic server, named by action: a cloud project renamed or deleted, a landing
  // chat synced, shared or copied, and THE TEAM'S AI -- its keys (`team-key-*`, the key itself
  // rides here), its model server (`team-server-*`, with its token) and its default harness
  // (`team-harness-*`). The shell builds each request from a fixed table (apps/desktop/lib/
  // cloudkeys.js, cloudchat.js); `error` is the server's own refusal, or the shell's sentence;
  // `harness_set`: the harness a first team connect chose; `field`: the naming input a refused
  // save is about. Absent on a shell older than this page.
  cloudProjectWrite?: (change: import('./utils/cloudProjects').CloudChange) => Promise<{ ok: boolean; error?: string; status?: number; agents?: boolean; harness_set?: string; field?: string; data?: { id: string; synced?: string[]; title?: string } }>
  // Fires when the user comes back from the hosted side, or signs in or out there.
  // Returns an unsubscribe fn.
  onCloudChanged: (cb: () => void) => () => void
  // 5c: one-click generate via `claude setup-token` (browser OAuth) → stores the token.
  generateSubscriptionToken: (projectId: number) =>
    Promise<CredentialPushResult & { code?: string }>
  cancelSubscriptionToken: (projectId: number) => Promise<{ ok: boolean }>
  // The same for the workspace — just me, on this computer: MAIN stores it in the workspace's
  // keys here; the token never reaches the page. Absent on a shell older than this page.
  generateWorkspaceSubscriptionToken?: (workspaceId: number) =>
    Promise<{ ok: boolean; error?: string; code?: string }>
  cancelWorkspaceSubscriptionToken?: (workspaceId: number) => Promise<{ ok: boolean }>
  // 5d: CREATE-time generate — captures the token into a MAIN pending slot (no
  // projectId yet); add-project stores it. The token NEVER reaches the renderer.
  // `code` routes the UI: 'unsupported' means one-click can never work on this OS
  // (Windows — no PTY), so the row must offer the paste lane instead of a retry.
  generateSubscriptionTokenPending: () => Promise<{ ok: boolean; error?: string; code?: string }>
  cancelPendingToken: () => Promise<{ ok: boolean }>
  openExternal: (url: string) => Promise<{ ok: boolean; error?: string }>
  openFolder?: (path: string) => Promise<{ ok: boolean; error?: string }>
  // AI providers → Remove the Claude API key ('anthropic') or sign out of a subscription.
  clearProjectCredential?: (projectId: number, kind: 'anthropic' | 'claude' | 'codex') =>
    Promise<{ ok: boolean; live?: boolean; error?: string }>
  // `ready`: the update is downloaded and verified, so installShellUpdate installs it.
  getShellUpdate: () => Promise<{ version: string; ready?: boolean } | null>
  onShellUpdate: (cb: (info: { version: string; ready?: boolean }) => void) => () => void
  openDownloadPage: () => Promise<void>
  // Install the downloaded update (quits the app), or open the download page when it cannot.
  // Absent on a shell older than this page.
  installShellUpdate?: () => Promise<{ ok: boolean; how?: string; reason?: string }>
  // Same-session UI OTA: pull the staged bundle version + subscribe to the push.
  // onUiUpdate returns an unsubscribe fn (call it in effect cleanup).
  getUiUpdate: () => Promise<{ version: string } | null>
  onUiUpdate: (cb: (info: { version: string }) => void) => () => void
  // Lifecycle (existed at runtime, now typed).
  start: () => Promise<{ ok: boolean }>
  stop: () => Promise<{ ok: boolean }>
  restart: () => Promise<{ ok: boolean }>
  getConfig: () => Promise<{ debug?: boolean; intelligence_level?: string } | null>
  // Debug observability.
  recentLogs: () => Promise<LogEntry[]>
  setDebug: (enabled: boolean) => Promise<{ ok: boolean }>
  revealLogFile: () => Promise<{ ok: boolean; path?: string; error?: string }>
  // Gzip+base64 the on-disk log bundle for the feedback "Attach app logs" flow.
  getLogBundle: () => Promise<{ ok: boolean; data?: string; bytes?: number; error?: string }>
}

interface Window {
  varic?: VaricBridge
  // Injected by the desktop app's backend into index.html (core/desktop_spa.py): the version of the UI bundle CURRENTLY being served. Lets the renderer suppress
  // the Reload banner once a staged bundle is the one actually running.
  __VARIC_UI_VERSION__?: string
  // Injected by the backend inside the desktop app only (see runnerStatus.isFixedUserHost).
  __VARIC_FIXED_USER__?: boolean
  // Set by the desktop app's cloud window on the HOSTED page (see runnerStatus.isCloudWindowHost).
  varicCloudWindow?: boolean
  /** The local pages the desktop shell hands back from its hosted view (cloud-preload.js). */
  varicCloudHandsBack?: readonly string[]
  // /config.js (public/config.js; the web image rewrites it at start). See runnerStatus.isWebOperatorHost
  // and runnerStatus.isTrialServer; `desktopReleases`: utils/serverDownload.releasesBase; `desktopScheme`:
  // utils/openInApp.appScheme.
  __VARIC_CONFIG__?: { webOperator?: boolean; trial?: boolean; desktopReleases?: string; desktopScheme?: string }
}
