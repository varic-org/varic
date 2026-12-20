// preload.js loaded against a stand-in `electron`. `invoke` answers { channel, payload }, so
// a test reads which channel a bridge method targets.
const Module = require('module');
const path = require('path');

function loadPreload() {
  let exposed = null;
  const electron = {
    contextBridge: { exposeInMainWorld: (_name, api) => { exposed = api; } },
    ipcRenderer: { invoke: (channel, payload) => Promise.resolve({ channel, payload }), on: () => {}, removeListener: () => {} },
  };
  const load = Module._load;
  Module._load = (request, parent, isMain) => (request === 'electron' ? electron : load(request, parent, isMain));
  try {
    const file = path.join(__dirname, '..', 'preload.js');
    delete require.cache[require.resolve(file)];
    require(file);
  } finally {
    Module._load = load;
  }
  return exposed;
}

// method -> the channel it invokes (the subscribe-style members and `backend` are not invokes).
async function channelsOf(api) {
  const out = {};
  for (const [name, member] of Object.entries(api)) {
    if (typeof member !== 'function' || /^on[A-Z]/.test(name)) continue;
    out[name] = (await member(1)).channel;
  }
  return out;
}

// THE SURFACE: every method the page is offered, and the channel it invokes. `on*` members
// subscribe; they invoke nothing.
const SURFACE = {
  pickFolder: 'pick-folder', pickProjectFolder: 'pick-project-folder', initGitRepo: 'init-git-repo',
  addProject: 'add-project', projectDeleted: 'project-deleted', workspaceCreated: 'workspace-created', setProjectToken: 'set-project-token',
  generateSubscriptionToken: 'generate-subscription-token', cancelSubscriptionToken: 'cancel-subscription-token',
  generateWorkspaceSubscriptionToken: 'generate-workspace-subscription-token', cancelWorkspaceSubscriptionToken: 'cancel-workspace-subscription-token',
  generateSubscriptionTokenPending: 'generate-subscription-token-pending', cancelPendingToken: 'cancel-pending-token',
  openExternal: 'open-external', openFolder: 'open-folder', openCloud: 'open-cloud', cloudSignOut: 'cloud-sign-out',
  workspaceMenuDone: 'workspace-menu-done', teamWorkspaces: 'team-workspaces', openTeamWorkspace: 'open-team-workspace',
  getConfig: 'get-config', saveTeamNudge: 'save-team-nudge',
  appVersion: 'app-version', server: 'server', servers: 'servers', serverVersion: 'server-version', switchServer: 'switch-server', chooseServer: 'choose-server', forgetServer: 'forget-server', installHosted: 'install-hosted', start: 'start', stop: 'stop', restart: 'restart', status: 'status',
  recentLogs: 'recent-logs', setDebug: 'set-debug', revealLogFile: 'reveal-log-file', getLogBundle: 'get-log-bundle',
  runnerControl: 'runner-control',
  getShellUpdate: 'get-shell-update', openDownloadPage: 'open-download-page', installShellUpdate: 'install-shell-update', getUiUpdate: 'get-ui-update',
};
const SUBSCRIBERS = ['onWorkspaceMenu', 'onLog', 'onStatus', 'onShellUpdate', 'onUiUpdate', 'onCloudChanged', 'onServerVersion'];
// What the bridge offered when the shell stored project secrets and proxied the hosted
// server. A method back on it would seal a secret in a folder nothing reads.
const GONE = [
  'persistCloudSession', 'clearCloudSession',                   // the cloud view signs in by itself
  'openCloudWindow',                                            // no second window: `openCloud`
  'setProjectKey', 'setProjectProviderKey',                     // PUT  /projects/{id}/credentials/
  'disposeProjectSecrets',                                      // nothing sealed; `projectDeleted`
  'setProjectAppEnv', 'sealProjectAppEnv',                      // PUT  /projects/{id}/app-env/
  'setProjectEndpoint', 'clearProjectEndpoint',                 // PUT, DELETE /projects/{id}/endpoint/
  'getPushState',                                               // GET  /projects/{id}/credentials/
  'linkGitHubRepo',                                             // POST /api/agent/workflow/github/link-repo/
  'generateCodexAuth', 'generateCodexAuthPending', 'cancelPendingCodexAuth',
  'listTickets', 'addTicket',                                   // GET, POST /tickets/
  'enableBridge',                                               // the extension is cloud-only
  'cloudProjects', 'cloudRead', 'cloudAccount', 'cloudProjectWrite', // a team workspace is the team page's own
];

module.exports = { GONE, SUBSCRIBERS, SURFACE, loadPreload, channelsOf };
