'use strict';
// For smoke_backend.js (split out for the file-size ceiling): the bridge, and a project
// deleted over HTTP while its ticket is running.
const fs = require('fs');
const path = require('path');
const { execFileSync } = require('child_process');

const { sleep, descendants, alive, goneWithin } = require('./smoke_procs');
const { GONE, loadPreload, channelsOf } = require('../test/preload_kit');

// Put after the worker stub's `set -e`: while `holdFile` exists the worker says which process
// it is and then does nothing, the way a model call in flight does.
const holdLine = (holdFile) => `if [ -e '${holdFile}' ]; then echo $$ > '${holdFile}.pid'; sleep 600; fi\n`;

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

// A second project, its ticket left mid-call by the held worker, deleted the way the page
// deletes: DELETE over HTTP, then `projectDeleted` on the bridge.
async function deleteMidTicket({ app, call, check, spawned, repo, holdFile, token, budgetS, keepPid }) {
  console.log('\n== a project deleted over HTTP while its ticket is running ==');
  const added = await app.backend.ipc.addProject(app.ctx, { name: 'smoke-2', folderPath: repo, rulebook_enabled: false, harness_id: 'claude', model_access: 'subscription', oauth_token: token });
  check('8. a second project is added, with its own runner', added.ok === true && !added.warning
    && !!app.supervisor.runners.get(added.project && added.project.id), JSON.stringify(added).replace(token, '…'));
  if (!added.ok) return;
  const pid = added.project.id;
  const runnerPid = app.supervisor.runners.get(pid).proc.pid;
  fs.writeFileSync(holdFile, '');
  const made = await call('POST', `/tickets/?project_id=${pid}`, {
    type: 'feature', prerequisites: [], what_to_do: 'add a hello file', acceptance_criteria: ['HELLO_E2E.txt exists'], notes: '',
  });
  await call('PATCH', `/tickets/${made.data && made.data.id}/?project_id=${pid}`, { current_status: 'ready', new_status: 'queued' });
  const held = () => { try { return Number(fs.readFileSync(`${holdFile}.pid`, 'utf8')) || 0; } catch { return 0; } };
  for (const end = Date.now() + budgetS * 1000; Date.now() < end && !held(); await sleep(300));
  const workerPid = held();
  await sleep(300); // the worker's own `sleep` is started the line after it writes its pid
  const tree = descendants([runnerPid]).filter(alive);
  check(`8. its ticket is running: the worker is alive under the runner (${tree.length} processes)`,
    !!workerPid && tree.includes(workerPid) && tree.length >= 3, `worker=${workerPid} tree=${tree}`);
  // What `git worktree list` says in the user's folder: the main tree first, then the runner's.
  const worktrees = () => execFileSync('git', ['-C', repo, 'worktree', 'list', '--porcelain'], {
    env: { PATH: process.env.PATH, HOME: process.env.HOME, GIT_CONFIG_GLOBAL: '/dev/null', GIT_CONFIG_NOSYSTEM: '1' },
  }).toString().split('\n').filter((line) => line.startsWith('worktree ')).map((line) => line.slice(9));
  const during = worktrees();
  check(`8. the run's worktree is registered in the user's repository (${during.slice(1).join(', ')})`,
    during.length === 2 && /\/tmp\/varic-worktree/.test(during[1]) && fs.existsSync(during[1]), during.join(','));

  const early = await app.backend.ipc.projectDeleted(app.ctx, { projectId: pid });
  check('8. told before the DELETE, the app stops nothing: the server still lists the project',
    early.ok === false && alive(runnerPid) && alive(workerPid), JSON.stringify(early));
  const deleted = await call('DELETE', `/projects/${pid}/`);
  check('8. DELETE /projects/{id}/ as the page -> 204', deleted.status === 204, String(deleted.status));
  const t0 = Date.now();
  const told = await app.backend.ipc.projectDeleted(app.ctx, { projectId: pid });
  const snap = app.supervisor.snapshot();
  check(`8. projectDeleted -> { ok }, and the runner is no longer the app's (${((Date.now() - t0) / 1000).toFixed(1)}s)`,
    told.ok === true && !(pid in snap.runners) && !app.supervisor.runners.has(pid), JSON.stringify([told, snap.runners]));
  const left = await goneWithin(tree, 8000);
  check(`8. the runner and everything under it are gone (${tree.length} checked, ${((Date.now() - t0) / 1000).toFixed(1)}s after)`,
    left.length === 0, `left: ${left}`);
  fs.rmSync(holdFile, { force: true });
  const after = worktrees();
  check('8. `git worktree list` there shows the main tree and nothing else, and the run\'s worktree is off the disk',
    after.length === 1 && fs.realpathSync(after[0]) === fs.realpathSync(repo) && during.slice(1).every((dir) => !fs.existsSync(dir))
    && fs.existsSync(path.join(repo, '.git')), `${after.join(',')} | on disk: ${during.slice(1).filter((dir) => fs.existsSync(dir))}`);
  const others = Object.entries(snap.runners).filter(([key]) => String(key) !== String(pid));
  check('8. the other project\'s runner, the box agent and the server are untouched',
    snap.orchestrator.status === 'up' && String(keepPid) in snap.runners && others.length === 2 && others.every(([, r]) => r.status === 'up')
    && (await call('GET', `/projects/${keepPid}/`)).status === 200, JSON.stringify(snap));
  check('8. the deleted project is gone for the page too', (await call('GET', `/projects/${pid}/`)).status === 404);
}

module.exports = { holdLine, checkSurface, deleteMidTicket };
