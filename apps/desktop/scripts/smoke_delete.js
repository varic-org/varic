'use strict';
// For smoke_backend.js (split out for the file-size ceiling): the bridge.
const path = require('path');
const { execFileSync } = require('child_process');

const { GONE, loadPreload, channelsOf } = require('../test/preload_kit');

// The REAL main.js and preload.js.
async function checkSurface(check) {
  console.log('== the bridge: what the page is offered, and what main.js answers ==');
  const main = JSON.parse(execFileSync(process.execPath, [path.join(__dirname, '..', 'test', 'main_channels.js')], {
    env: { PATH: process.env.PATH, HOME: process.env.HOME, TMPDIR: process.env.TMPDIR },
  }).toString());
  const api = loadPreload();
  const offered = Object.values(await channelsOf(api));
  const stillOffered = GONE.filter((name) => name in api);
  check(`bridge: none of the ${GONE.length} methods that sealed a secret in the shell is offered, and backend is "django"`,
    stillOffered.length === 0 && api.backend === 'django', stillOffered.join(','));
  const sealing = main.handle.filter((channel) => /^(set-project-(key|provider-key|app-env|endpoint)|seal-|dispose-|persist-cloud|clear-cloud|generate-codex|enable-bridge)/.test(channel));
  check('bridge: main.js registers no handler that seals one', sealing.length === 0, sealing.join(','));
  check(`bridge: every method that is offered has a handler, and no handler is without one (${main.handle.length} channels)`,
    JSON.stringify([...main.handle].sort()) === JSON.stringify([...offered].sort()) && main.handle.includes('project-deleted'),
    `${main.handle.join(',')} vs ${offered.join(',')}`);
  check('bridge: the window is built with the preload and context isolation alone', JSON.stringify(main.webPreferences) === '["preload","contextIsolation"]');
}

module.exports = { checkSurface };
