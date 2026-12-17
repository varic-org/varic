// The children the app starts BESIDE the server: one runner per project on this computer
// (its spawn spec is lib/spawnargs.js `runnerSpawn`), and the one box agent that runs setup
// for all of them.
//
// Both are spawned through the Supervisor's `addRunner`, so a stop, a quit and the server
// dying (django.js `serverGone`) reach them exactly as they reach a runner.
//
// The box agent's environment is built FROM NOTHING, like the server's. It carries the BOX
// token under the same name the server's environment uses for the app's host token
// (VARIC_HOST_TOKEN): two secrets, one name, never one environment — `boxSpec` refuses to
// build one that would hold the app's.
const { spawn } = require('child_process');
const fs = require('fs');
const path = require('path');

const cfg = require('../config');
const hostenv = require('../hostenv');
const { childPath, runnerSpawn } = require('../spawnargs');
const { servicesRoot, WINDOWS_ENV } = require('./launch');

const BOX_ARGS = ['-m', 'runner.tether', 'host_agent.main', 'run', '--local'];
const BOX_INHERITED = ['HOME', 'TMPDIR', 'LANG', ...(process.platform === 'win32' ? WINDOWS_ENV : [])];
const inheritedEnv = (env) => ({
  ...Object.fromEntries(BOX_INHERITED.filter((name) => env[name]).map((name) => [name, env[name]])),
  ...Object.fromEntries(Object.entries(env).filter(([name, value]) => value && name.toUpperCase().startsWith('OTEL_'))),
});
const boxKey = (id) => `box:${id}`;
const isBoxKey = (key) => typeof key === 'string' && key.startsWith('box:');
// The runner's own cleaner, run in a deleted project's folder (services/runner/clear_worktrees.py).
const CLEAR_ARGS = ['-m', 'runner.clear_worktrees'];
const CLEAR_TIMEOUT_MS = 20000;
// VARIC_TAG is in the runner's worktree names; the runner reads it from this same process.env.
const CLEAR_INHERITED = ['HOME', 'TMPDIR', 'LANG', 'VARIC_TAG'];
// project id -> its folder, as the server said while it still listed the project.
const folders = new Map();

// VARIC_PYTHON is a source run's way to give the runner another interpreter; a packaged app
// has one Python, its own.
const runnerPython = (ctx, python) => (ctx.packaged ? python : process.env.VARIC_PYTHON || python);

// The runner's exit when the server refuses its token (services/runner/session_mode.py):
// the project's token was rotated, or the project is gone.
const TOKEN_REFUSED = 3;

// One runner for one row of the server's local projects. A folder that is gone is said once
// and not spawned: the runner would only exit at start. The Supervisor restarts nothing; the
// one restart is here — a runner that exits TOKEN_REFUSED on its own has its row read again
// (`reread`, django.js `hostProjects`) and is started once more if the token changed.
function startRunner(ctx, row, python, reread) {
  if (!ctx.supervisor || !row || !row.repo_path || !row.runner_token) return false;
  folders.set(row.id, row.repo_path);
  if (!fs.existsSync(row.repo_path)) {
    ctx.log({ stream: 'stderr', line: `[varic] project ${row.id}: its folder ${row.repo_path} is not there, so its runner was not started.` });
    return false;
  }
  const sup = ctx.supervisor;
  const fresh = !sup.runners.has(row.id);
  const child = sup.addRunner(row.id, runnerSpawn({
    python: runnerPython(ctx, python),
    port: ctx.runtime.port,
    token: row.runner_token,
    repoRoot: row.repo_path,
    sourceRoot: servicesRoot(ctx),
    pycacheDir: hostenv.pycacheDir(ctx.appDir),
    claudeBinDir: hostenv.claudeBinDir(ctx.packaged),
    debug: !!(cfg.loadConfig(ctx.appDir) || {}).debug,
    userPathDeps: hostenv.userPathDeps(ctx.packaged),
  }));
  if (fresh && reread) {
    // A stop we asked for sets `_stopping` before the exit, so it never lands here.
    child.on('status', function onStatus(status) {
      if (status !== 'exited' || child.exitCode !== TOKEN_REFUSED || child._stopping) return;
      child.removeListener('status', onStatus);
      retoken(ctx, sup, child, row, python, reread);
    });
  }
  return true;
}

async function retoken(ctx, sup, child, row, python, reread) {
  const say = (why) => ctx.log({ stream: 'stderr', line: `[varic] project ${row.id}: the server refused its runner's token, ${why}, so the runner was left stopped.` });
  let now;
  try {
    now = (await reread(ctx)).find((r) => r.id === row.id);
  } catch (e) {
    return say(`and its projects could not be read again (${e && e.message})`);
  }
  // A stop, a restart, a removal or a Start from the panel while the server answered.
  if (ctx.supervisor !== sup || sup.runners.get(row.id) !== child || child.proc) return;
  if (!now) return say('and the server no longer lists the project');
  if (now.runner_token === row.runner_token) return say('and the server still has the same one');
  await sup.removeRunner(row.id);
  if (ctx.supervisor === sup && !sup.runners.has(row.id)) startRunner(ctx, now, python, reread);
}

// A deleted project's runner has stopped (django.js `projectDeleted`): what its killed ticket
// left in the user's repository — under /tmp/varic-worktrees-<repo>/ (older: /tmp/varic-worktree*),
// still registered there — is removed by
// the runner's own code, which is what knows which worktrees are its own; the user's folder
// and the worktrees they made are not among them. The folder is the one the server named
// before it forgot the project. Its environment is built FROM NOTHING, like the box agent's.
// Resolves when the cleaner has ended or been killed at `timeoutMs`; never rejects, and a
// failure is one log line — the project is deleted either way.
function clearWorktrees(ctx, pid, python, { spawnFn = spawn, timeoutMs = CLEAR_TIMEOUT_MS } = {}) {
  const repo = folders.get(pid);
  folders.delete(pid);
  if (!repo || !fs.existsSync(repo)) return Promise.resolve();
  const env = {
    PATH: childPath({ existingPath: process.env.PATH, userPathDeps: hostenv.userPathDeps(ctx.packaged) }),
    PYTHONPATH: servicesRoot(ctx),
    PYTHONPYCACHEPREFIX: hostenv.pycacheDir(ctx.appDir),
  };
  for (const name of CLEAR_INHERITED) if (process.env[name]) env[name] = process.env[name];
  return new Promise((resolve) => {
    let tail = '';
    let timer = null;
    const done = (why) => {
      clearTimeout(timer);
      if (why) ctx.log({ stream: 'stderr', line: `[varic] project ${pid}: the worktrees its runner left in ${repo} were not cleared (${why}).` });
      resolve();
    };
    let proc;
    try {
      proc = spawnFn(runnerPython(ctx, python), [...CLEAR_ARGS], { cwd: repo, env, stdio: ['ignore', 'ignore', 'pipe'] });
    } catch (e) {
      return done(e.message);
    }
    proc.stderr.on('data', (d) => { tail = (tail + d).slice(-400); });
    timer = setTimeout(() => {
      tail = `stopped after ${timeoutMs / 1000}s`;
      try { proc.kill('SIGKILL'); } catch { /* already gone */ }
    }, timeoutMs);
    proc.on('error', (e) => done(e.message));
    proc.on('close', (code) => done(code === 0 ? '' : tail.trim().split('\n').pop() || `exit ${code}`));
  });
}

// The runtimes setup installs (R743): ONE store for every server profile and for dev and
// packaged builds alike, never under APP_DIR. Only the box agent's pre-step writes it; the
// sandbox lets every setup command read and run it and none write it (setup_core/sandbox.py).
function runtimeStore(env, platform = process.platform) {
  if (platform === 'darwin') return path.join(env.HOME || '', 'Library', 'Application Support', 'varic-runtimes');
  if (platform === 'win32') return path.join(env.LOCALAPPDATA || env.APPDATA || '', 'varic-runtimes');
  return path.join(env.XDG_DATA_HOME || path.join(env.HOME || '', '.local', 'share'), 'varic-runtimes');
}

// The pinned mise (scripts/bundle-mise.sh): Resources/mise, or build/mise in dev. Named even
// when a dev run has not staged it -- the pre-step then says it cannot install a runtime.
// Deliberately not on PATH: nothing but the pre-step runs it.
const miseBin = (packaged, platform = process.platform) => path.join(
  packaged ? process.resourcesPath : path.resolve(__dirname, '..', '..', 'build'),
  'mise', platform === 'win32' ? 'mise.exe' : 'mise',
);

function boxSpec({ env, python, servicesDir, appDir, port, boxToken, hostToken, claudeBinDir, userPathDeps, mise }) {
  if (!boxToken || boxToken === hostToken) throw new Error('the worker agent was not given a token of its own');
  return {
    command: python,
    args: [...BOX_ARGS],
    cwd: servicesDir,
    env: {
      ...inheritedEnv(env),
      PATH: childPath({ existingPath: env.PATH, claudeBinDir, userPathDeps }),
      PYTHONPATH: servicesDir,
      PYTHONUNBUFFERED: '1',
      PYTHONPYCACHEPREFIX: hostenv.pycacheDir(appDir),
      VARIC_URL: `http://127.0.0.1:${port}`,
      VARIC_HOST_TOKEN: boxToken,
      VARIC_HOST_WORK_KINDS: 'setup,agents',
      VARIC_WORKSPACE_ROOT: path.join(appDir, 'box'),
      VARIC_MISE_BIN: mise || miseBin(false),
      VARIC_RUNTIME_STORE: runtimeStore(env),
    },
  };
}

async function mintBoxTokens(ctx) {
  const res = await fetch(`${ctx.runtime.baseUrl}/api/devtools/host/local-box/`, {
    method: 'POST',
    headers: { 'X-Varic-Host-Token': ctx.hostToken },
    signal: AbortSignal.timeout(30000),
  });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  const rows = await res.json();
  if (!Array.isArray(rows)) throw new Error('not a list');
  return rows;
}

let starting = null; // { sup, promise }: one mint per supervisor at a time

// The box agent is up, or is started now. Asking the server for a token ENDS the previous
// agent's token and whatever it held, so the server is asked only when no agent is alive:
// at start, after the first project is created (before that there is no box), and — the
// Supervisor restarts nothing — the next time either happens after an agent has exited.
// That is the whole restart policy: an agent that dies is replaced, with a new token, at the
// next start or the next project, and never in a loop. Never throws.
function ensureBox(ctx, python) {
  const sup = ctx.supervisor;
  if (!sup || !ctx.runtime.baseUrl) return Promise.resolve(false);
  if (starting && starting.sup === sup) return starting.promise;
  const promise = startBox(ctx, sup, python).catch((e) => {
    // Never the token: only the reason.
    ctx.log({ stream: 'stderr', line: `[varic] setup on this computer is not available: its agent was not started (${e && e.message}).` });
    return false;
  }).finally(() => { if (starting && starting.promise === promise) starting = null; });
  starting = { sup, promise };
  return promise;
}

async function startBox(ctx, sup, python) {
  for (const [key, child] of sup.runners) if (isBoxKey(key) && child.proc) return true;
  const baseUrl = ctx.runtime.baseUrl;
  const rows = await mintBoxTokens(ctx);
  let up = false;
  for (const row of rows) {
    // A stop or a restart while the server was answering: that supervisor is not ours to add to.
    if (ctx.supervisor !== sup || ctx.runtime.baseUrl !== baseUrl) return false;
    const spec = boxSpec({
      env: process.env,
      python,
      servicesDir: servicesRoot(ctx),
      appDir: ctx.appDir,
      port: ctx.runtime.port,
      boxToken: row && row.token,
      hostToken: ctx.hostToken,
      claudeBinDir: hostenv.claudeBinDir(ctx.packaged),
      userPathDeps: hostenv.userPathDeps(ctx.packaged),
      mise: miseBin(ctx.packaged),
    });
    const key = boxKey(row.box_id);
    if (sup.runners.has(key)) await sup.removeRunner(key); // the one that exited
    if (ctx.supervisor !== sup || ctx.runtime.baseUrl !== baseUrl) return false;
    sup.addRunner(key, spec);
    up = true;
  }
  return up;
}

module.exports = { BOX_ARGS, BOX_INHERITED, CLEAR_ARGS, boxKey, isBoxKey, boxSpec, clearWorktrees, ensureBox, miseBin, runtimeStore, startRunner };
