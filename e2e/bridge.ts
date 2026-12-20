/** `window.varic` under the desktop profile's backend: a copy of VARIC_BRIDGE in
 * infra/scripts/journeys/_browser_harness.py (keep the two in step). */
export const VARIC_BRIDGE = `
(() => {
  const ok = async () => ({ ok: true })
  const nothing = async () => null
  const off = () => () => {}
  const snap = { orchestrator: { state: 'running', pid: 1, restarts: 0 }, runners: {} }
  window.varic = {
    backend: 'django',
    pickFolder: async () => ({ canceled: true }),
    pickProjectFolder: async () => ({ canceled: true }),
    initGitRepo: ok,
    addProject: async () => ({ ok: false, canceled: true }),
    setProjectToken: ok,
    generateSubscriptionToken: async () => ({ ok: false, error: 'not available in a test' }),
    cancelSubscriptionToken: ok,
    generateSubscriptionTokenPending: async () => ({ ok: false, error: 'not available in a test' }),
    cancelPendingToken: ok,
    openExternal: ok,
    getConfig: async () => ({ debug: false }),
    appVersion: async () => '0.0.0-e2e',
    start: ok, stop: ok, restart: ok,
    status: async () => snap,
    recentLogs: async () => [],
    setDebug: ok,
    revealLogFile: ok,
    getLogBundle: async () => ({ ok: false, error: 'not available in a test' }),
    runnerControl: async () => ({ ok: true, snapshot: snap }),
    onLog: off, onStatus: off,
    getShellUpdate: nothing, onShellUpdate: () => {}, openDownloadPage: async () => {},
    getUiUpdate: nothing, onUiUpdate: off,
    projectDeleted: ok,
    workspaceCreated: ok,
    openCloudWindow: ok,
    teamWorkspaces: async () => ({ origin: null, host: '', state: 'none', ever: false, email: '', workspaces: [] }),
    onCloudChanged: off,
  }
})()
`

/** A user who has already seen the setup checklist (it opens over a project's first visit). */
export const SEEN_CHECKLIST =
  "(() => { const get = Storage.prototype.getItem;" +
  " Storage.prototype.getItem = function (k) {" +
  " return String(k).startsWith('varic.checklist.opened.') ? '1' : get.call(this, k) } })()"
