// The bridge, main.js's half: what the REAL main.js registers (test/main_channels.js, run in
// a child) against what preload.js offers (test/preload.test.js pins that half).
//
// What rides on it: a method with no handler is one dead button, and nothing else catches it
// — no type checks a channel name. And the shell stores no project secret: a handler back on
// the list would seal one in a folder nothing reads.
const { test } = require('node:test');
const assert = require('node:assert');
const { execFileSync } = require('child_process');
const fs = require('fs');
const os = require('os');
const path = require('path');

const { SURFACE, loadPreload, channelsOf } = require('./preload_kit');

function mainChannels(env = {}) {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), 'varic-main-'));
  try {
    return JSON.parse(execFileSync(process.execPath, [path.join(__dirname, 'main_channels.js')], {
      env: { PATH: process.env.PATH, HOME: home, TMPDIR: home, ...env },
    }).toString());
  } finally {
    fs.rmSync(home, { recursive: true, force: true });
  }
}
const sorted = (list) => [...list].sort();

test('main.js registers these channels, in this order', () => {
  const main = mainChannels();
  assert.deepEqual(main.handle, [
    'pick-folder', 'set-project-token', 'generate-subscription-token-pending', 'cancel-pending-token',
    'generate-subscription-token', 'cancel-subscription-token',
    'generate-workspace-subscription-token', 'cancel-workspace-subscription-token', 'open-external', 'open-folder', 'workspace-menu-done', 'open-cloud', 'cloud-sign-out', 'team-workspaces', 'open-team-workspace',
    'get-config', 'app-version', 'server', 'servers', 'server-version', 'switch-server', 'choose-server', 'forget-server', 'install-hosted', 'get-shell-update', 'open-download-page', 'install-shell-update', 'get-ui-update',
    'start', 'stop', 'restart', 'status', 'recent-logs', 'set-debug', 'save-team-nudge', 'reveal-log-file', 'get-log-bundle',
    'runner-control', 'pick-project-folder', 'init-git-repo', 'add-project', 'project-deleted', 'workspace-created',
  ]);
  assert.deepEqual(main.on, ['get-palette-sync']);
  assert.deepEqual(main.webPreferences, ['preload', 'contextIsolation']);
});

test('main.js registers a handler for every method on the bridge and for no other', async () => {
  const main = mainChannels();
  assert.deepEqual(sorted(main.handle), sorted(Object.values(await channelsOf(loadPreload()))));
  assert.deepEqual(sorted(main.handle), sorted(Object.values(SURFACE)));
});

// There is one backend. The variable that used to choose is not read: naming the old one
// starts the same app, with the same channels, on the same data dir.
test('VARIC_BACKEND chooses nothing', () => {
  const plain = mainChannels();
  for (const value of ['orchestrator', 'django', 'nonsense']) {
    assert.deepEqual(mainChannels({ VARIC_BACKEND: value }), plain);
  }
});
