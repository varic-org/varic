// The app's backend: services/backend (Django, config.settings_desktop: one SQLite file, no
// Redis, no celery, no Docker), from source or packaged (./launch.js says where its Python,
// code and UI come from). `preload.js` still calls it `backend: 'django'`.
//
// EVERYTHING main.js ASKS OF IT:
//
//   prepare(ctx)                 before the port and the host token are minted;
//                                `{ ok:false, error }` stops the start.
//   buildSpecs(ctx, { port })    -> { serverSpec, runnerSpecs } for the Supervisor.
//   cancelStart()                a stop or quit while `prepare` is still at work.
//   afterStart(ctx)              fire-and-forget once the server is spawned.
//   loadUi(ctx)                  put the web UI (or one sentence saying why not) in the window.
//   ipc.*                        the bodies of 'add-project', 'set-project-token',
//                                'generate-subscription-token', 'cancel-subscription-token',
//                                'generate-workspace-subscription-token',
//                                'cancel-workspace-subscription-token',
//                                'project-deleted'.
//
// What is here rather than in main.js, and why:
//
//   * The database is migrated BEFORE the server starts (`prepare`), so a migration that
//     fails stops the start with one sentence instead of a server answering 500s. Data a
//     NEWER app wrote is refused there, untouched, and a database about to be migrated is
//     copied first (services/backend/core/schema_guard.py).
//   * The server's environment is built FROM NOTHING (`serverEnv`). Not one variable of the
//     shell that launched the app reaches it unless it is named there.
//   * Every key the server uses derives from the install secret (./install-secret.js),
//     which this module keeps in memory and hands over in that environment only — never
//     argv, never a log line, never process.env (the runners inherit that).
//   * The app signs itself in (./session.js); the page never sees a login screen.
//   * Runners are started from what the SERVER says its local projects are (`afterStart`),
//     not from a registry file; the box agent that runs setup is started beside them
//     (./children.js).
//
// Every failure a person would see ends as ONE SENTENCE in the window (`fail`), with the
// detail in the log, and never as a blank window or a hang.
const crypto = require('crypto');
const fs = require('fs');
const path = require('path');

const { isServerDir } = require('../devdata');
const gitcheck = require('../gitcheck');
// The CREATE-time capture slot, the same instance 'generate-subscription-token-pending'
// fills (lib/ipc-connect.js) — that handler is shared and unchanged.
const { pendingToken } = require('../ipc-connect');
const children = require('./children');
const signin = require('./signin');
const { loadInstallSecret } = require('./install-secret');
const { SERVER_ARGS, INHERITED, paths, serverEnv, cliPath, python: findPython } = require('./launch');
const { MIGRATE_ARGS, REFUSED, runMigrate } = require('./migrate');
const { pageUrl } = require('./page');
const { isDark, palette } = require('../cloudview-paint');
const session = require('./session');

const READY_MARKER = '__VARIC_API_BASE__';

// Memory only. `secret` and `python` are written by a successful `prepare`; `failure` is
// the sentence the window is showing; `session` and `ready` belong to one base URL; `cancel`
// is the start in flight (an AbortController), for a stop that arrives before there is a server.
const state = { preparing: false, cancel: null, secret: null, python: null, failure: null, session: null, ready: null };

function showPage(ctx, text, opts) {
  const win = ctx.win;
  if (!win || win.isDestroyed()) return;
  Promise.resolve(win.loadURL(pageUrl(text, { ...opts, dark: isDark(ctx), palette: palette(ctx) }))).catch(() => {});
}

function fail(ctx, sentence, opts) {
  state.failure = sentence;
  state.failureOpts = opts;
  ctx.log({ stream: 'stderr', line: `[varic] ${sentence}` });
  showPage(ctx, sentence, opts);
  return { ok: false, error: sentence };
}

// main.js's startServices is not single-flight, and this is seconds long: a second start
// that arrives meanwhile is turned away here, or it would migrate again and spawn a second
// server over the first.
async function prepare(ctx, opts) {
  if (state.preparing) return { ok: false, error: 'Varic is already starting.' };
  state.preparing = true;
  state.cancel = new AbortController();
  try {
    return await prepareOnce(ctx, opts);
  } finally {
    state.preparing = false;
    state.cancel = null;
  }
}

// A stop or a quit that arrives while `prepare` is still migrating. main.js has no
// supervisor to stop yet; without this the migration ran on and the server was then
// spawned AFTER the stop.
function cancelStart() {
  if (state.cancel) state.cancel.abort();
}

async function prepareOnce(ctx, { env = process.env, spawnFn, timeoutMs, updates = require('../updates') } = {}) {
  Object.assign(state, { secret: null, python: null, failure: null, failureOpts: undefined, session: null, ready: null });
  // A server's own profile (lib/devdata.js `serverDir`). Anything else is some other install's
  // folder — an app from before this backend keeps its data without the suffix, one from before
  // per-server profiles in the bare `-backend` base — and is never opened.
  if (!isServerDir(ctx.appDir)) {
    return fail(ctx, 'Varic cannot start: the local backend keeps its data in its server\'s own folder, and was not given it.');
  }
  const { python, error } = findPython(ctx, env);
  if (error) return fail(ctx, error);
  const p = paths(ctx);
  let secret;
  try {
    secret = loadInstallSecret({ appDir: ctx.appDir, dbPath: p.dbPath, safeStorage: ctx.safeStorage });
  } catch (e) {
    return fail(ctx, e.message);
  }
  // `migrate` opens the database before the server has had the chance to make its folder
  // (config/gunicorn_desktop.py does, owner-only — the same mode here).
  try {
    fs.mkdirSync(p.dataDir, { recursive: true, mode: 0o700 });
  } catch (e) {
    return fail(ctx, `Varic cannot start: its data folder ${p.dataDir} could not be created (${e.message}).`);
  }
  // main.js assigns the window only after the call that got us here returns.
  await Promise.resolve();
  showPage(ctx, '', { starting: true });
  // Settings load needs a port and a host token to exist; migrate serves nothing, so it
  // gets a port nobody listens on and a token nobody is ever told.
  const migrated = await runMigrate({
    python,
    cwd: p.backendDir,
    env: serverEnv({ env, ...p, ...shellFacts(ctx), port: 0, installSecret: secret, hostToken: crypto.randomBytes(32).toString('hex') }),
    spawnFn,
    timeoutMs,
    signal: state.cancel.signal,
  });
  if (migrated.stopped) {
    const sentence = 'Varic was stopped before it finished starting.';
    showPage(ctx, sentence, { restart: true });
    return { ok: false, error: sentence };
  }
  if (!migrated.ok) {
    for (const line of migrated.tail.split('\n').slice(-20)) {
      if (line.trim()) ctx.log({ stream: 'stderr', line: `[migrate] ${line}` });
    }
    if (migrated.timedOut) return fail(ctx, 'Varic could not start: preparing its local database took longer than three minutes and was stopped.');
    // A refusal is the backend's own whole sentence (data from a newer app; no safety copy).
    const own = migrated.code === REFUSED && migrated.tail.split('\n').map((l) => l.trim()).reverse().find((l) => l.startsWith('Varic '));
    return fail(ctx, own || 'Varic could not start: preparing its local database failed. The log has the reason.');
  }
  state.secret = secret;
  state.python = python;
  // Both checks run in the background, are packaged-only unless a manifest URL is in the
  // environment, and never throw.
  updates.scheduleOtaCheck(ctx);
  updates.scheduleShellUpdateCheck(ctx);
  return { ok: true };
}

// What the server is told about the shell that started it (./launch.js `serverEnv`).
const shellFacts = (ctx) => ({
  uiCacheDir: ctx.uiCacheDir, apiUrl: ctx.apiUrl, shellVersion: ctx.appVersion, voiceToken: ctx.voiceToken, voiceTokenOrigin: ctx.voiceTokenOrigin,
});

function buildSpecs(ctx, { port }) {
  const p = paths(ctx);
  return {
    serverSpec: {
      command: state.python,
      args: [...SERVER_ARGS],
      cwd: p.backendDir,
      env: {
        ...serverEnv({ env: process.env, ...p, ...shellFacts(ctx), port, installSecret: state.secret, hostToken: ctx.hostToken }),
        PATH: cliPath(ctx, process.env.PATH),
      },
    },
    // Started in afterStart, from the server's own answer.
    runnerSpecs: [],
  };
}

// Why the server child is gone. config/gunicorn_desktop.py writes a whole sentence for the
// reasons a person can act on ("Varic is already running on …"); that sentence is shown as
// it is. Anything else it printed is a log line, not something to put in a window.
function exitSentence(server) {
  const own = [...server.logs].reverse().find((e) => /^(Varic|The Varic) /.test(e.line.trim()));
  return `Varic could not start: its local server stopped while starting. ${own ? own.line.trim() : 'The log has the reason.'}`;
}

// Does OUR server answer `/` with the UI? A stranger holding the port answers 200 too, so the
// body is read; one that cannot be read is not vouched for.
async function answers(baseUrl) {
  try {
    const res = await fetch(`${baseUrl}/`, { signal: AbortSignal.timeout(5000) });
    return res.ok && (await res.text()).includes(READY_MARKER);
  } catch {
    return false; // not up yet
  }
}

// Polled one attempt at a time so that a server that has already exited ends the wait at once.
async function waitForServer(ctx, baseUrl, { attempts = 300, intervalMs = 100 } = {}) {
  for (let i = 0; i < attempts; i++) {
    const server = ctx.supervisor && ctx.supervisor.server;
    if (!server || ctx.runtime.baseUrl !== baseUrl) return { ok: false, stopped: true };
    if (server.status === 'exited') return { ok: false, error: exitSentence(server) };
    if (await answers(baseUrl)) return { ok: true };
    await new Promise((r) => setTimeout(r, intervalMs));
  }
  return { ok: false, error: 'Varic could not start: its local server did not become ready. The log has the reason.' };
}

// One wait per start, shared by loadUi and afterStart.
function whenReady(ctx, opts) {
  const baseUrl = ctx.runtime.baseUrl;
  if (!baseUrl) return Promise.resolve({ ok: false, stopped: true });
  if (!state.ready || state.ready.baseUrl !== baseUrl) {
    state.ready = { baseUrl, promise: waitForServer(ctx, baseUrl, opts) };
  }
  return state.ready.promise;
}

async function loadUi(ctx, opts) {
  if (!ctx.win || ctx.win.isDestroyed()) return;
  if (state.failure) return void showPage(ctx, state.failure, state.failureOpts);
  const baseUrl = ctx.runtime.baseUrl;
  if (!baseUrl) return;
  const ready = await whenReady(ctx, opts);
  if (!ready.ok) return void (ready.stopped || fail(ctx, ready.error));
  let signedIn;
  try {
    signedIn = await session.signIn(baseUrl, ctx.hostToken);
  } catch (e) {
    return void fail(ctx, `Varic could not start: ${e.message}`);
  }
  if (ctx.runtime.baseUrl !== baseUrl || !ctx.win || ctx.win.isDestroyed()) return;
  state.session = { baseUrl, ...signedIn };
  try {
    await session.setWindowCookies(ctx.win, baseUrl, signedIn);
  } catch (e) {
    return void fail(ctx, `Varic could not start: the window could not be signed in (${e && e.message}).`);
  }
  Promise.resolve(ctx.win.loadURL(`${baseUrl}/`)).catch(() => {});
  // The sign-in is what makes a fresh install's workspace, and with it "This computer": at
  // afterStart there was no workspace, so no box agent, and an agent with no project sat on
  // "Varic's helper on this computer is not running" until a restart. A live agent is left be.
  children.ensureBox(ctx, state.python);
}

// A call the app makes as the signed-in user. Resolves { ok, status, data }; throws only
// when the server cannot be reached or will not sign the app in.
async function api(ctx, method, pathname, body) {
  const baseUrl = ctx.runtime.baseUrl;
  if (!state.session || state.session.baseUrl !== baseUrl) {
    state.session = { baseUrl, ...(await session.signIn(baseUrl, ctx.hostToken)) };
  }
  const res = await fetch(`${baseUrl}/api/devtools${pathname}`, {
    method,
    headers: { 'Content-Type': 'application/json', ...session.authHeaders(baseUrl, state.session) },
    body: body === undefined ? undefined : JSON.stringify(body),
    signal: AbortSignal.timeout(30000),
  });
  let data = null;
  try { data = await res.json(); } catch { /* no body, or not JSON */ }
  return { ok: res.ok, status: res.status, data };
}

function detail(res) {
  const d = res.data && res.data.detail;
  return `HTTP ${res.status}${typeof d === 'string' && d ? ` — ${d}` : ''}`;
}

// The server's local projects with what a runner needs: [{ id, repo_path, runner_token }].
async function hostProjects(ctx) {
  const res = await fetch(`${ctx.runtime.baseUrl}/api/devtools/host/local-projects/`, {
    headers: { 'X-Varic-Host-Token': ctx.hostToken },
    signal: AbortSignal.timeout(30000),
  });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  const rows = await res.json();
  if (!Array.isArray(rows)) throw new Error('not a list');
  return rows;
}

const startRunner = (ctx, row) => children.startRunner(ctx, row, state.python, hostProjects);

const SERVER_GONE = 'Varic\'s local server stopped unexpectedly, so the work it was running has been stopped. Restart Varic to carry on.';

// The server dying AFTER it was ready (a crash, a kill, out of memory). Nothing else
// notices: the window stays on a dead address and every runner polls a closed port. Its
// runners are stopped, the window says so with a Restart button, and the runtime descriptor
// is made to say what is true — main.js's `start` answers `{ ok: true, ...runtime }` while
// its supervisor is set, so `ok: false` and no address here is what the UI is told, and
// every IPC body that reads `baseUrl` answers "Services not running." main.js replaces the
// whole descriptor on the next start or restart.
function serverGone(ctx, sup) {
  // Every child beside the server: the runners and the box agent ('box:<id>').
  for (const id of sup.runners.keys()) sup.stopRunner(id).catch(() => {});
  Object.assign(ctx.runtime, { port: null, baseUrl: null, ok: false, error: SERVER_GONE });
  state.session = null;
  state.ready = null;
  fail(ctx, SERVER_GONE, { restart: true });
}

// The Supervisor's own signal, read and not changed: its server child emits 'status'.
// A stop we asked for turns `exited` into `down` within the same tick (Child.stop), and a
// stop or restart replaces main.js's supervisor; an exit nobody asked for stays `exited`.
function watchServer(ctx) {
  const sup = ctx.supervisor;
  const server = sup.server;
  const check = () => {
    if (server.status !== 'exited' || ctx.supervisor !== sup) return;
    server.removeListener('status', onStatus);
    serverGone(ctx, sup);
  };
  function onStatus(status) {
    if (status === 'exited') setImmediate(check);
  }
  server.on('status', onStatus);
  check(); // it may have gone between becoming ready and now
}

async function afterStart(ctx, opts) {
  const ready = await whenReady(ctx, opts);
  if (!ready.ok) return ready; // loadUi is the one that says so
  watchServer(ctx);
  let rows;
  try {
    rows = await hostProjects(ctx);
  } catch (e) {
    ctx.log({ stream: 'stderr', line: `[varic] could not list local projects, so no runner was started: ${e && e.message}` });
    return { ok: false };
  }
  for (const row of rows) startRunner(ctx, row);
  await children.ensureBox(ctx, state.python);
  return { ok: true };
}

// Stored in the server's database, encrypted under the install secret. Nothing is sealed
// here, and neither value is ever logged or returned.
async function putCredentials(ctx, pid, { token, key }, what = 'token') {
  const body = {};
  if (token) body.claude_oauth_token = token;
  if (key) body.anthropic_key = key;
  let res;
  try {
    res = await api(ctx, 'PUT', `/projects/${pid}/credentials/`, body);
  } catch (e) {
    return { ok: false, error: `The ${what} was not saved: ${e && e.message}` };
  }
  if (!res.ok) return { ok: false, error: `The ${what} was not saved: ${detail(res)}` };
  const stored = res.data && (!token || res.data.subscription_set === true) && (!key || res.data.anthropic_set === true);
  if (!stored) return { ok: false, error: `The ${what} was not saved: the local server did not store it.` };
  return { ok: true, live: true };
}
const putToken = (ctx, pid, token) => putCredentials(ctx, pid, { token });

// The same two kept for the workspace instead — just me, on this computer — when the wizard said
// the AI is the whole workspace's (R616): one write, whole or not at all. Null, or why not.
async function putWorkspaceKeys(ctx, workspaceId, { token, key }) {
  const keys = { ...(token && { subscription: token }), ...(key && { anthropic: key }) };
  const res = await api(ctx, 'PUT', `/workspaces/${workspaceId}/ai-keys/`, { keys }).catch((e) => ({ ok: false, status: 0, data: { detail: e && e.message } }));
  const held = res.ok && Array.isArray(res.data && res.data.keys) && Object.keys(keys).every((p) => res.data.keys.some((k) => k.provider === p));
  return held ? null : res.ok ? 'the local server did not store it.' : detail(res);
}

function projectId(raw) {
  const pid = typeof raw === 'string' ? Number(raw) : raw;
  return Number.isInteger(pid) && pid > 0 ? pid : null;
}

async function addProject(ctx, { name, harness_id, oauth_token, model_access, anthropic_key, folderPath, rulebook_enabled, setup_enabled, workspace_id } = {}) {
  if (!ctx.supervisor || !ctx.runtime.baseUrl) return { ok: false, error: 'Services not running.' };
  const dir = typeof folderPath === 'string' ? folderPath.trim() : '';
  if (!dir) return { ok: false, error: 'No folder selected.' };
  if (!gitcheck.isGitRepo(dir)) return { ok: false, error: 'Not a git repository.' };

  // A token captured before the project existed wins over a pasted one; take() empties
  // the slot, so a create that fails puts it back rather than burning a finished sign-in.
  const taken = pendingToken.take();
  const token = (taken || oauth_token || '').trim();
  const key = typeof anthropic_key === 'string' ? anthropic_key.trim() : '';
  const restore = () => { if (taken) pendingToken.set(taken); };
  // The wizard named the workspace (R616): the project is created in it, and Claude kept for it.
  const forWorkspace = Number.isInteger(workspace_id) && workspace_id > 0;

  let created;
  try {
    created = await api(ctx, 'POST', '/projects/', {
      name: name || path.basename(dir),
      execution_mode: 'local',
      repo_path: dir,
      harness_id: harness_id || undefined,
      // How the project pays for Claude. Unnamed, the server keeps its own default.
      model_access: typeof model_access === 'string' && model_access ? model_access : undefined,
      rulebook_enabled: typeof rulebook_enabled === 'boolean' ? rulebook_enabled : undefined,
      setup_enabled: typeof setup_enabled === 'boolean' ? setup_enabled : undefined,
      workspace_id: forWorkspace ? workspace_id : undefined,
    });
  } catch (e) {
    restore();
    return { ok: false, error: `create failed: ${e && e.message}` };
  }
  if (!created.ok || !created.data) {
    restore();
    return { ok: false, error: `create failed: ${detail(created)}` };
  }
  const project = created.data;

  let warning, warning_kind;
  if (token || key) {
    // Storing a credential does not choose it: `model_access` on the create did that.
    const what = token && key ? 'Claude credentials were' : token ? 'subscription token was' : 'Anthropic API key was';
    // A workspace that refuses it falls back to the project — the page's rule (createExtras.ts),
    // so a finished sign-in is never burned — and says so in the page's words.
    const refused = forWorkspace ? await putWorkspaceKeys(ctx, workspace_id, { token, key }) : undefined;
    const stored = refused === null ? { ok: true } : await putCredentials(ctx, project.id, { token, key }, token ? 'token' : 'key');
    if (!stored.ok) warning = `Project created, but its ${what} not saved (${stored.error}). ${token ? 'Connect Claude again' : 'Add the key again'} from the project.`;
    else if (refused) warning = `Saved for this project only — the workspace write failed: ${refused}`;
    if (warning) warning_kind = 'credential';
  }
  try {
    const row = (await hostProjects(ctx)).find((r) => r.id === project.id);
    if (!row || !startRunner(ctx, row)) throw new Error('the server did not list it with a folder');
  } catch (e) {
    if (!warning) {
      warning = `Project created, but its runner could not be started (${e && e.message}). Restart Varic to start it.`;
      warning_kind = 'runner';
    }
  }
  // The first project on this computer is what makes its box: the agent starts now.
  await children.ensureBox(ctx, state.python);
  // `warning_kind` is which door fixes it on the page: 'credential' has one, 'runner' has none.
  return { ok: true, project, warning, warning_kind };
}

async function setProjectToken(ctx, { projectId: raw, oauth_token } = {}) {
  const pid = projectId(raw);
  if (!pid) return { ok: false, error: 'Invalid projectId.' };
  if (!oauth_token || !oauth_token.trim()) return { ok: false, error: 'Claude subscription token required.' };
  if (!ctx.runtime.baseUrl) return { ok: false, error: 'Services not running.' };
  return putToken(ctx, pid, oauth_token.trim());
}

// One click (./signin.js), then the same store as a pasted token: a project's, or the
// workspace's on this computer (R616). The token is never returned and never logged.
async function generateSubscriptionToken(ctx, { projectId: raw } = {}) {
  const pid = projectId(raw);
  if (!pid) return { ok: false, error: 'Invalid projectId.' };
  if (!ctx.runtime.baseUrl) return { ok: false, error: 'Services not running.' };
  return signin.capture(ctx, `p${pid}`, (token) => putToken(ctx, pid, token));
}
const cancelSubscriptionToken = async (_ctx, { projectId: raw } = {}) => signin.cancel(`p${projectId(raw)}`);

async function generateWorkspaceSubscriptionToken(ctx, { workspaceId: wid } = {}) {
  if (!Number.isSafeInteger(wid) || wid <= 0) return { ok: false, error: 'Invalid workspaceId.' };
  if (!ctx.runtime.baseUrl) return { ok: false, error: 'Services not running.' };
  return signin.capture(ctx, `w${wid}`, async (token) => {
    const refused = await putWorkspaceKeys(ctx, wid, { token });
    return refused === null ? { ok: true } : { ok: false, error: `The token was not saved: ${refused}` };
  });
}
const cancelWorkspaceSubscriptionToken = async (_ctx, { workspaceId: wid } = {}) => signin.cancel(`w${wid}`);

// The page deleted a project over HTTP; its runner is still this app's child. The page is
// not taken at its word: the runner is stopped only once the SERVER no longer lists the
// project, so a wrong id stops nothing. The id is never reused and was listed before any
// runner was started for it, so "not listed" can only mean deleted — no start can race this.
// The runner ends what it started (services/runner/proctree.py) inside the Supervisor's grace.
// The box agent stays up: the box outlives its projects, and asking for a new token would end
// whatever it holds. Last, the worktrees the stopped runner left in the user's repository are
// removed (./children.js `clearWorktrees`); `opts` is the tests' and never the page's.
async function projectDeleted(ctx, { projectId: raw } = {}, opts) {
  const pid = projectId(raw);
  if (!pid) return { ok: false, error: 'Invalid projectId.' };
  const sup = ctx.supervisor;
  if (!sup || !ctx.runtime.baseUrl) return { ok: false, error: 'Services not running.' };
  let rows;
  try {
    rows = await hostProjects(ctx);
  } catch (e) {
    return { ok: false, error: `Could not confirm the project is gone, so its runner was left running: ${e && e.message}` };
  }
  if (rows.some((row) => row.id === pid)) return { ok: false, error: 'That project still exists, so its runner was left running.' };
  if (ctx.supervisor === sup) await sup.removeRunner(pid);
  await children.clearWorktrees(ctx, pid, state.python, opts);
  return { ok: true };
}

module.exports = {
  prepare,
  cancelStart,
  buildSpecs,
  afterStart,
  loadUi,
  ipc: {
    addProject, setProjectToken, generateSubscriptionToken, cancelSubscriptionToken,
    generateWorkspaceSubscriptionToken, cancelWorkspaceSubscriptionToken, projectDeleted,
  },
  // For the tests and the smoke; main.js uses only the members above.
  MIGRATE_ARGS, SERVER_ARGS, INHERITED, paths, serverEnv, runMigrate, pageUrl, state,
};
