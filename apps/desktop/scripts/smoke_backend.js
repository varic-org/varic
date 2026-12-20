#!/usr/bin/env node
// Smoke for the app's backend WITHOUT Electron: the real adapter (lib/backend/django.js),
// the real Supervisor, the real Django backend and the real runner, driven the way main.js
// drives them, with a recording stand-in for the window and a stub `claude`.
//
//   VARIC_BACKEND_PYTHON=/path/to/venv/bin/python node apps/desktop/scripts/smoke_backend.js
//       [--fail=migrate|token|second|port|newer]     one failure path instead of the journey
//
//   SMOKE_RESOURCES=<dir>   the PACKAGED layout: run the adapter as an installed app would,
//                           on an assembled `Resources/` (scripts/smoke_install.js)
//   SMOKE_ROOT=<dir>   where the throwaway run dir is made (default: the OS temp dir)
//   SMOKE_KEEP=1       leave the run dir behind
//   SMOKE_BUDGET_S     seconds a ticket may take (default 90)
//
// NOTHING OF YOURS IS TOUCHED. Before any app code is loaded, this process's environment
// is replaced: HOME, TMPDIR, the app dir and the repo are all inside one fresh run dir, and
// the keychain is a base64 stand-in. It binds 127.0.0.1 on ports the OS hands out, calls no
// model, and whatever it started is stopped — then checked gone, by port and by pid.
const fs = require('fs');
const os = require('os');
const path = require('path');
const crypto = require('crypto');
const net = require('net');
const { spawn, execFileSync } = require('child_process');

const DESKTOP = path.resolve(__dirname, '..');
const REPO_ROOT = path.resolve(DESKTOP, '..', '..');
const FAIL_MODE = (process.argv.find((a) => a.startsWith('--fail=')) || '').slice(7) || null;
const TOKEN = 'sk-ant-oat01-smoke-FAKE-not-a-real-token';
const CANARY = 'smoke-canary-must-not-reach-the-server';
const VOICE = 'smoke-voice-token-for-the-server-alone';
const MODEL_ENV = ['ANTHROPIC_API_KEY', 'ANTHROPIC_AUTH_TOKEN', 'ANTHROPIC_BASE_URL', 'CLAUDE_CODE_OAUTH_TOKEN'];
const BOX_ENV = ['HOME', 'LANG', 'PATH', 'PYTHONPATH', 'PYTHONPYCACHEPREFIX', 'PYTHONUNBUFFERED', 'TMPDIR', 'VARIC_HOST_TOKEN', 'VARIC_HOST_WORK_KINDS', 'VARIC_MISE_BIN', 'VARIC_RUNTIME_STORE', 'VARIC_URL', 'VARIC_WORKSPACE_ROOT'];

const install = require('./smoke_install');
const { pressSetup } = require('./smoke_setup_press');
const RESOURCES = process.env.SMOKE_RESOURCES ? fs.realpathSync(process.env.SMOKE_RESOURCES) : null;
const packagedLayout = RESOURCES ? install.layout(RESOURCES) : {};
const python = RESOURCES ? packagedLayout.python : process.env.VARIC_BACKEND_PYTHON;
if (packagedLayout.error || !python || !fs.existsSync(python)) {
  console.error(packagedLayout.error || 'smoke: set VARIC_BACKEND_PYTHON to a Python with services/backend/requirements-desktop.txt installed.');
  process.exit(2);
}
if (FAIL_MODE && (!['migrate', 'token', 'second', 'port', 'newer'].includes(FAIL_MODE) || (RESOURCES && FAIL_MODE === 'migrate'))) {
  console.error(`smoke: unknown --fail=${FAIL_MODE}${RESOURCES ? ' for the packaged layout' : ''}`);
  process.exit(2);
}

// ── the throwaway world, and an environment that knows nothing else ──────────
const smokeRoot = path.resolve(process.env.SMOKE_ROOT || os.tmpdir());
const keep = process.env.SMOKE_KEEP === '1';
const budgetS = Number(process.env.SMOKE_BUDGET_S) || 90;
fs.mkdirSync(smokeRoot, { recursive: true });
const RUN = fs.realpathSync(fs.mkdtempSync(path.join(smokeRoot, 'run-')));
const dirs = Object.fromEntries(['home', 'tmp', 'bin', 'repo'].map((n) => [n, path.join(RUN, n)]));
if (RESOURCES) dirs.bin = packagedLayout.bin; // where a packaged app looks for `claude`
for (const d of Object.values(dirs)) fs.mkdirSync(d, { recursive: true });
const BASE_DIR = path.join(RUN, packagedLayout.baseName || 'varic-desktop-dev-backend');
const [APP_DIR, DATA_DIR] = [`${BASE_DIR}-s-000000000000`, require('../lib/devdata').personalDir(BASE_DIR)];
for (const d of [APP_DIR, DATA_DIR]) fs.mkdirSync(d, { recursive: true });
const TAG = `-smoke-${process.pid}`;
const SAW = path.join(RUN, 'worker_saw.txt');

for (const key of Object.keys(process.env)) delete process.env[key];
Object.assign(process.env, {
  PATH: [dirs.bin, path.dirname(python), '/usr/local/bin', '/usr/bin', '/bin'].join(path.delimiter),
  HOME: dirs.home,
  TMPDIR: dirs.tmp,
  LANG: 'en_US.UTF-8',
  PYTHONDONTWRITEBYTECODE: '1',
  // Packaged, neither is read: both name a Python that is not there.
  VARIC_BACKEND_PYTHON: FAIL_MODE === 'migrate' || RESOURCES ? path.join(RUN, 'no-such-python') : python,
  VARIC_PYTHON: RESOURCES ? path.join(RUN, 'no-such-python') : python,
  // The stub below must be the `claude` the runner finds, never a staged bundle.
  VARIC_USE_SYSTEM_CLIS: '1',
  // What infra/scripts/e2e_desktop_backend.py gives its runner (the first is the runner's
  // own batch planner, services/runner/main.py). The runner inherits this process's
  // environment (lib/spawnargs.js), exactly as it inherits Electron's.
  VARIC_ORCHESTRATOR: 'python',
  VARIC_BARE_WORKER: '0',
  VARIC_CONTEXT_PACK: '0',
  VARIC_TAG: TAG,
  E2E_WORKER_SAW: SAW,
  E2E_SCAN_SAW: path.join(RUN, 'scan_saw.txt'),
  // A developer's shell. None reaches the server or the box agent; no runner gets the four.
  SMOKE_CANARY: CANARY,
  VARIC_OTHER_CANARY: CANARY,
  ...Object.fromEntries(MODEL_ENV.map((name) => [name, CANARY])),
});

// The setup step needs the Agent SDK in that Python and the stand-in CLI that speaks to it.
const SDK_STUB = path.join(REPO_ROOT, 'infra', 'scripts', 'e2e_desktop_claude_stub.py');
let canSetup = fs.existsSync(SDK_STUB);
try { execFileSync(python, ['-c', 'import claude_agent_sdk'], { stdio: 'ignore' }); } catch { canSetup = false; }

if (RESOURCES) process.resourcesPath = RESOURCES; // what Electron sets in an installed app
// Only now: app code, which reads process.env and os.homedir() as it finds them.
const backend = require('../lib/backend/django');
const session = require('../lib/backend/session');
const { secretPath } = require('../lib/backend/install-secret');
const { Supervisor } = require('../lib/supervisor');
const { freePort } = require('../lib/ports');
const kit = require('../test/backend_django_kit'); // the recording window, and what it shows

let passed = 0;
let failed = 0;
function check(label, cond, detail = '') {
  if (cond) { passed += 1; console.log(`  PASS  ${label}`); } else { failed += 1; console.log(`  FAIL  ${label}  ${detail}`); }
  return !!cond;
}
const { sleep, processTable, descendants, alive, listening, goneWithin } = require('./smoke_procs');
const { holdLine, checkSurface, deleteMidTicket } = require('./smoke_delete');
const HOLD = path.join(RUN, 'hold'); // while it exists, the worker stub stops where it starts

// ── stand-ins for Electron ───────────────────────────────────────────────────
const safeStorage = {
  isEncryptionAvailable: () => true,
  encryptString: (s) => Buffer.from(`smoke:${Buffer.from(s, 'utf8').toString('base64')}`, 'utf8'),
  decryptString: (buf) => {
    if (!buf.toString('utf8').startsWith('smoke:')) throw new Error('not sealed by this stand-in');
    return Buffer.from(buf.toString('utf8').slice(6), 'base64').toString('utf8');
  },
};

const shown = (win) => (/^data:/.test(win.loads[win.loads.length - 1] || '') ? kit.shown(win).replace(/<title>.*?<\/title>|<[^>]+>/g, '') : kit.shown(win));

// Every process this smoke starts, for the "nothing is left" check.
const spawned = [];
function recordingSpawn(command, args, opts) {
  const proc = spawn(command, args, opts);
  spawned.push({ pid: proc.pid, command, args, env: opts.env, cwd: opts.cwd });
  return proc;
}

// One "app": the state main.js owns, and its startServices(), statement for statement.
function makeApp({ signInToken = null, holdPort = false } = {}) {
  const app = { win: kit.fakeWin(), supervisor: null, runtime: { port: null, token: null, baseUrl: null }, hostToken: null, logs: [], held: null };
  const ctx = {
    appRoot: DESKTOP, appDir: APP_DIR, dataDir: DATA_DIR, uiCacheDir: path.join(APP_DIR, 'ui'), packaged: !!RESOURCES,
    apiUrl: 'https://hosted.example.test', appVersion: '0.0.0-smoke', voiceToken: VOICE, voiceTokenOrigin: 'https://hosted.example.test',
    safeStorage,
    log: (entry) => app.logs.push(String(entry.line)),
    get win() { return app.win; },
    get supervisor() { return app.supervisor; },
    get runtime() { return app.runtime; },
    // --fail=token: the server is started with one token and the app signs in with another.
    get hostToken() { return app.signingIn && signInToken ? signInToken : app.hostToken; },
  };
  app.ctx = ctx;
  app.backend = backend;
  app.startServices = async () => {
    if (app.supervisor) return { ok: true, ...app.runtime };
    const prep = await app.backend.prepare(ctx, { spawnFn: recordingSpawn });
    if (!prep.ok) return prep;
    app.hostToken = crypto.randomBytes(32).toString('hex');
    const port = await freePort();
    if (holdPort) {
      app.heldSockets = new Set();
      app.held = net.createServer((sock) => { app.heldSockets.add(sock); sock.on('error', () => {}); });
      await new Promise((r) => app.held.listen(port, '127.0.0.1', r));
    }
    const { serverSpec, runnerSpecs } = app.backend.buildSpecs(ctx, { port });
    app.supervisor = new Supervisor({ serverSpec, runnerSpecs, spawnFn: recordingSpawn });
    app.supervisor.on('log', (e) => app.logs.push(`[${e.source}] ${e.line}`));
    app.supervisor.start();
    app.runtime = { port, token: null, baseUrl: `http://127.0.0.1:${port}` };
    app.signingIn = true;
    app.afterStart = app.backend.afterStart(ctx).catch(() => {});
    return { ok: true, ...app.runtime };
  };
  app.stop = async () => {
    if (app.held) {
      for (const sock of app.heldSockets) sock.destroy();
      await new Promise((r) => app.held.close(r));
      app.held = null;
    }
    app.backend.cancelStart();
    if (!app.supervisor) return;
    await app.supervisor.stop();
    app.supervisor = null;
    app.runtime = { port: null, token: null, baseUrl: null };
  };
  return app;
}

function git(...args) {
  return execFileSync('git', ['-c', 'user.name=smoke', '-c', 'user.email=smoke@test.invalid', ...args], {
    cwd: dirs.repo, env: { PATH: process.env.PATH, HOME: dirs.home, GIT_CONFIG_GLOBAL: '/dev/null', GIT_CONFIG_NOSYSTEM: '1' },
  }).toString().trim();
}

function setUpRepoAndStub() {
  git('init', '-q', '-b', 'main');
  git('config', 'commit.gpgsign', 'false');
  fs.writeFileSync(path.join(dirs.repo, 'README.md'), 'seed\n');
  git('add', '-A');
  git('commit', '-q', '-m', 'init');
  // The stub worker is the e2e's own, read out of it so there is one definition.
  const stub = execFileSync(python, ['-c',
    'import sys; sys.path.insert(0, sys.argv[1]); import e2e_desktop_backend as m; sys.stdout.write(m.STUB_CLAUDE)',
    path.join(REPO_ROOT, 'infra', 'scripts')], { env: { PATH: process.env.PATH, HOME: dirs.home, PYTHONDONTWRITEBYTECODE: '1' } }).toString()
    .replace('set -e\n', () => `set -e\n${holdLine(HOLD)}`); // a function: the line holds a `$$`
  fs.writeFileSync(path.join(dirs.bin, canSetup ? 'claude-print' : 'claude'), stub, { mode: 0o755 });
  if (!canSetup) return;
  // The SDK's stand-in is `claude`; anything that is not an SDK call it hands to the worker stub.
  fs.writeFileSync(path.join(dirs.bin, 'claude'), fs.readFileSync(SDK_STUB), { mode: 0o755 });
  process.env.E2E_STUB_FALLBACK = path.join(dirs.bin, 'claude-print');
}
// Every path under the folder, `.git` included, and every file's bytes, as one digest.
const folderSum = () => execFileSync('/bin/sh', ['-c', '(find . | sort; find . -type f -exec shasum {} + | sort) | shasum'], { cwd: dirs.repo }).toString().trim();
const worktrees = () => git('worktree', 'list', '--porcelain').split('\n').filter((l) => l.startsWith('worktree ')).length;
function commandsUnder(root, needle) {
  const table = processTable();
  const under = new Set(descendants([root], table));
  return table.filter(([pid, , command]) => under.has(pid) && command.includes(needle));
}
// A setup run by the box agent, left mid-command: the stand-in model runs `sleep 600`.
async function setupMidCommand(app, pid, headers) {
  console.log('\n== setup, run by the box agent, and left running a command ==');
  const before = folderSum();
  await pressSetup(`${app.runtime.baseUrl}/api/devtools/setup/capture/?project_id=${pid}`, headers, { say: 'STUB-STOP' }, check, 'main');
  let live = [];
  for (const end = Date.now() + 60000; Date.now() < end && !live.length; await sleep(300)) live = commandsUnder(spawned.find((s) => s.args.includes('host_agent.main')).pid, 'sleep 600');
  check('5b. the box agent ran the model\'s command, in a worktree of the folder and not in it', live.length > 0 && worktrees() === 2,
    `${live.length} live, ${worktrees()} worktrees\n${app.logs.filter((l) => l.startsWith('[box')).slice(-15).join('\n')}`);
  return () => check('6. the folder is byte-identical to before setup, with one worktree', folderSum() === before && worktrees() === 1, `${worktrees()} worktrees`);
}

// The box agent ('box:<id>'): the one child that runs setup for the projects on this computer.
const boxKeys = (app) => Object.keys(app.supervisor.snapshot().runners).filter((k) => k.startsWith('box:'));
function checkBox(app, label) {
  const keys = boxKeys(app);
  const agent = spawned.find((s) => s.args.includes('host_agent.main'));
  const up = keys.length === 1 && app.supervisor.snapshot().runners[keys[0]].status === 'up';
  // Up and still up: an agent whose token the server does not know exits at its first call.
  check(`${label}: the box agent is up (${keys[0]}), as \`runner.tether host_agent.main run --local\``,
    up && !!agent && agent.args.join(' ') === '-m runner.tether host_agent.main run --local', JSON.stringify(app.supervisor.snapshot().runners));
  if (!agent) return null;
  check(`${label}: its env is exactly the allowlist, with a token that is not the app's`,
    JSON.stringify(Object.keys(agent.env).sort()) === JSON.stringify(BOX_ENV) && !!agent.env.VARIC_HOST_TOKEN
    && agent.env.VARIC_HOST_TOKEN !== app.hostToken && !JSON.stringify(agent.env).includes(CANARY)
    && agent.env.VARIC_URL === app.runtime.baseUrl && agent.env.VARIC_WORKSPACE_ROOT === path.join(DATA_DIR, 'box', keys[0].slice('box:'.length)),
    Object.keys(agent.env).sort().join(' '));
  const said = app.logs.filter((l) => l.startsWith(`[${keys[0]}]`)).join('\n');
  check(`${label}: it was not refused, and its token is in no log line`, !/refused|Traceback/.test(said) && !app.logs.join('\n').includes(agent.env.VARIC_HOST_TOKEN), said);
  return agent.env.VARIC_HOST_TOKEN;
}

function secretsOf(app) {
  const server = spawned.find((s) => s.args.includes('gunicorn'));
  return [app.hostToken, server && server.env.VARIC_INSTALL_SECRET].filter(Boolean);
}

function checkNothingLeaked(app, label) {
  const values = secretsOf(app);
  const argv = JSON.stringify(spawned.map((s) => [s.command, s.args]).concat([process.argv]));
  const logs = app.logs.join('\n');
  check(`${label}: host token and install secret are in no argv`, values.length === 2 && values.every((v) => !argv.includes(v)));
  check(`${label}: ... and in no log line or window URL`, values.every((v) => !logs.includes(v) && !app.win.loads.join('\n').includes(v)));
  check(`${label}: ... and not in this process's environment (the runners inherit it)`,
    values.every((v) => !JSON.stringify(process.env).includes(v)));
}

async function stopAndVerify(app, label, port) {
  const pids = descendants(spawned.map((s) => s.pid)).filter(alive);
  const t0 = Date.now();
  await app.stop();
  const left = await goneWithin(pids, 3000);
  check(`${label}: every process is gone (${pids.length} checked, stop took ${((Date.now() - t0) / 1000).toFixed(1)}s)`, left.length === 0, `left: ${left}`);
  if (port) check(`${label}: nothing listens on 127.0.0.1:${port}`, !(await listening(port)));
}

// ── the journey ──────────────────────────────────────────────────────────────
async function journey() {
  const app = makeApp();
  await checkSurface(check);
  console.log('\n== start: migrate, server, sign-in, window ==');
  const started = await app.startServices();
  check('1. migrate succeeded and the services started', started.ok === true, JSON.stringify(started));
  if (!started.ok) { console.log(app.logs.join('\n')); return app; }
  const { baseUrl, port } = app.runtime;
  await app.backend.loadUi(app.ctx);
  check('1. the server became ready and the window was sent to it', app.win.loads[app.win.loads.length - 1] === `${baseUrl}/`, shown(app.win));
  check('1. the window showed the starting page first', decodeURIComponent(app.win.loads[0] || '').includes('aria-label="Varic is loading"'));

  const index = await (await fetch(`${baseUrl}/`)).text();
  check('1. GET / carries __VARIC_API_BASE__ and __VARIC_UI_VERSION__', index.includes('__VARIC_API_BASE__') && index.includes('__VARIC_UI_VERSION__'));
  const asset = (index.match(/(?:src|href)="(\/assets\/[^"]+)"/) || [])[1];
  const assetRes = asset ? await fetch(`${baseUrl}${asset}`) : null;
  check(`2. an asset is served (${asset})`, !!assetRes && assetRes.status === 200, assetRes ? String(assetRes.status) : 'no asset in index.html');
  const nope = await fetch(`${baseUrl}/api/nope`);
  check('2. /api/nope is a JSON 404, not the UI', nope.status === 404 && (nope.headers.get('content-type') || '').includes('json'), `${nope.status} ${nope.headers.get('content-type')}`);

  const jar = Object.fromEntries(app.win.cookies.map((c) => [c.name, c]));
  check('3. the window got sessionid (httpOnly) and csrftoken, as session cookies for this origin',
    !!jar.sessionid && !!jar.csrftoken && jar.sessionid.httpOnly === true && jar.csrftoken.httpOnly === false
    && app.win.cookies.every((c) => c.url === `${baseUrl}/` && !('expirationDate' in c) && c.sameSite === 'lax'),
    JSON.stringify(app.win.cookies.map((c) => ({ ...c, value: '…' }))));
  const asWindow = jar.sessionid && jar.csrftoken
    ? session.authHeaders(baseUrl, { sessionid: jar.sessionid.value, csrftoken: jar.csrftoken.value }) : {};
  const call = async (method, pathname, body) => {
    const res = await fetch(`${baseUrl}/api/devtools${pathname}`, {
      method, headers: { 'Content-Type': 'application/json', ...asWindow }, body: body === undefined ? undefined : JSON.stringify(body),
    });
    let data = null;
    try { data = await res.json(); } catch { /* empty */ }
    return { status: res.status, data };
  };
  check('3. those cookies are a signed-in session', (await call('GET', '/projects/')).status === 200);
  check('3. without them the API answers 401', (await fetch(`${baseUrl}/api/devtools/projects/`)).status === 401);

  const server = spawned.find((s) => s.args.includes('gunicorn'));
  // An installed app also names its own Chromium.
  const allowed = [...kit.ALLOWED, ...(RESOURCES ? ['PLAYWRIGHT_BROWSERS_PATH'] : [])].sort();
  check('env: the server process got exactly the allowlist', JSON.stringify(Object.keys(server.env).sort()) === JSON.stringify(allowed), Object.keys(server.env).sort().join(','));
  check('env: the voice token is in the server\'s environment and in no runner\'s, the box agent\'s, or a log line',
    server.env.VOICE_TOKEN === VOICE
    && spawned.filter((s) => s.args.includes('runner.main') || s.args.includes('host_agent.main') || s.args.includes('runner.clear_worktrees')).every((s) => !JSON.stringify(s.env).includes(VOICE))
    && !app.logs.join('\n').includes(VOICE));
  check('env: no canary from this process reached the server or migrate',
    spawned.filter((s) => !s.args.includes('runner.main')).every((s) => !JSON.stringify(s.env).includes(CANARY)));
  check('secret: backend-install.enc is 0600 and does not contain the secret',
    (fs.statSync(secretPath(DATA_DIR)).mode & 0o777) === 0o600 && !fs.readFileSync(secretPath(DATA_DIR), 'utf8').includes(server.env.VARIC_INSTALL_SECRET));
  check('data: the database is under <personal dir>/backend', fs.existsSync(path.join(DATA_DIR, 'backend', 'varic.sqlite3')));

  console.log('\n== add-project (the IPC body), then a ticket the way the UI queues it ==');
  await app.afterStart;
  // Sign-in makes "This computer" (box 1); loadUi starts its agent, unawaited: project-less agents run there.
  for (let i = 0; i < 40 && !boxKeys(app).length; i += 1) await sleep(250);
  check('4. signed in, before any project: one box agent, for This computer', boxKeys(app).join(',') === 'box:1', boxKeys(app).join(','));
  const added = await app.backend.ipc.addProject(app.ctx, { name: 'smoke', folderPath: dirs.repo, rulebook_enabled: false, harness_id: 'claude', model_access: 'subscription', oauth_token: TOKEN });
  check('4. add-project -> { ok, project } with no warning', added.ok === true && !!added.project && !added.warning, JSON.stringify(added).replace(TOKEN, '…'));
  if (!added.ok) return app;
  const pid = added.project.id;
  await sleep(2500);
  const runner = app.supervisor.snapshot().runners[pid];
  check('4. its runner is up, and still up 2.5s later', !!runner && runner.status === 'up', JSON.stringify(runner));
  const runnerEnv = spawned.find((s) => s.args.includes('runner.main'));
  check('4. the runner is under runner.tether and got none of the shell\'s four model variables',
    runnerEnv.args[1] === 'runner.tether' && MODEL_ENV.every((n) => !(n in runnerEnv.env)) && MODEL_ENV.every((n) => process.env[n] === CANARY));
  const boxToken = checkBox(app, '4. the first project');
  const creds = await call('GET', `/projects/${pid}/credentials/`);
  check('4. the token was stored by the server (subscription_set), and nothing was sealed per project',
    creds.status === 200 && creds.data.subscription_set === true && fs.readdirSync(DATA_DIR).filter((n) => /\.\d+\.enc$/.test(n)).length === 0);

  const made = await call('POST', `/tickets/?project_id=${pid}`, {
    type: 'feature', prerequisites: [], what_to_do: 'add a hello file', acceptance_criteria: ['HELLO_E2E.txt exists'], notes: '',
  });
  check('5. POST /tickets/ -> ready', made.status === 200 && made.data.status === 'ready', `${made.status} ${JSON.stringify(made.data)}`);
  if (made.status !== 200) return app;
  const tid = made.data.id;
  const queued = await call('PATCH', `/tickets/${tid}/?project_id=${pid}`, { current_status: 'ready', new_status: 'queued' });
  check('5. PATCH ready -> queued (never /run/)', queued.status === 200 && queued.data.status === 'queued', `${queued.status} ${JSON.stringify(queued.data)}`);
  let row = {};
  const deadline = Date.now() + budgetS * 1000;
  while (Date.now() < deadline) {
    const rows = await call('GET', `/tickets/?project_id=${pid}`);
    row = (rows.data || []).find((r) => r.id === tid) || {};
    if (['done', 'blocked'].includes(row.status)) break;
    await sleep(1000);
  }
  check(`5. the ticket is done within ${budgetS}s`, row.status === 'done', `status=${row.status} note=${JSON.stringify(row.last_run_note)}`);
  if (row.status !== 'done') console.log(app.logs.filter((l) => l.startsWith('[runner')).slice(-40).join('\n'));
  const saw = fs.existsSync(SAW) ? fs.readFileSync(SAW, 'utf8').split('\n') : ['', ''];
  check('5. the worker was handed the STORED token and no API key', saw[0] === TOKEN && saw[1] === '', `oauth=${!!saw[0]} api_key=${!!saw[1]}`);
  checkNothingLeaked(app, 'secrets');
  if (RESOURCES) install.checkPackaged({ check, spawned, resources: RESOURCES, repoRoot: REPO_ROOT });
  const repo2 = path.join(RUN, 'repo2');
  execFileSync('git', ['clone', '-q', dirs.repo, repo2], { env: { PATH: process.env.PATH, HOME: dirs.home, GIT_CONFIG_GLOBAL: '/dev/null', GIT_CONFIG_NOSYSTEM: '1' } });
  await deleteMidTicket({ app, call, check, spawned, repo: repo2, holdFile: HOLD, token: TOKEN, budgetS, keepPid: pid });
  const untouched = canSetup ? await setupMidCommand(app, pid, asWindow) : console.log('  SKIP  setup: no claude_agent_sdk in this Python');

  console.log('\n== stop ==');
  await stopAndVerify(app, '6. after stop', port);
  if (untouched) untouched();

  console.log('\n== start again on the same data: same secret, runner from the server\'s list ==');
  const firstSecret = server.env.VARIC_INSTALL_SECRET;
  const sealedBefore = fs.readFileSync(secretPath(DATA_DIR), 'utf8');
  spawned.length = 0;
  const again = makeApp();
  const restarted = await again.startServices();
  check('7. the second start succeeded', restarted.ok === true, JSON.stringify(restarted));
  if (!restarted.ok) return again;
  await again.backend.loadUi(again.ctx);
  await again.afterStart;
  const server2 = spawned.find((s) => s.args.includes('gunicorn'));
  check('7. the install secret is the same one, and its file was not rewritten',
    server2.env.VARIC_INSTALL_SECRET === firstSecret && fs.readFileSync(secretPath(DATA_DIR), 'utf8') === sealedBefore);
  check('7. a new host token and a new port', again.hostToken !== app.hostToken && again.win.loads[again.win.loads.length - 1] === `${again.runtime.baseUrl}/`);
  const runner2 = again.supervisor.snapshot().runners[pid];
  check('7. the project\'s runner was started from the host route', !!runner2 && runner2.status === 'up', JSON.stringify(again.supervisor.snapshot()));
  await sleep(2500);
  const boxToken2 = checkBox(again, '7. the second start');
  check('7. the box agent was given a NEW token', !!boxToken && !!boxToken2 && boxToken !== boxToken2);
  const port2 = again.runtime.port;
  await stopAndVerify(again, '7. after the second stop', port2);
  return again;
}

// ── the failure paths ────────────────────────────────────────────────────────
async function failMigrate() {
  const app = makeApp();
  const res = await app.startServices();
  check('migrate with a python that is not there: the start is refused', res.ok === false, JSON.stringify(res));
  await app.backend.loadUi(app.ctx);
  check('the window shows one sentence', /preparing its local database failed/.test(shown(app.win)) && !shown(app.win).includes('\n'), shown(app.win));
  check('the log has the reason', app.logs.some((l) => l.includes('ENOENT')), app.logs.join(' | '));
  check('no server was started', app.supervisor === null && !spawned.some((s) => s.args.includes('gunicorn')));
  return app;
}

async function failToken() {
  const app = makeApp({ signInToken: 'w'.repeat(64) });
  const res = await app.startServices();
  check('the server starts', res.ok === true, JSON.stringify(res));
  const { port, baseUrl } = app.runtime;
  await app.backend.loadUi(app.ctx);
  check('a wrong host token: the window shows one sentence', /refused the app's sign-in \(HTTP 403\)/.test(shown(app.win)), shown(app.win));
  check('the UI was never loaded and no cookie was set', !app.win.loads.includes(`${baseUrl}/`) && app.win.cookies.length === 0);
  await app.afterStart;
  check('no runner was started, and the log says why', Object.keys(app.supervisor.snapshot().runners).length === 0
    && app.logs.some((l) => l.includes('could not list local projects')));
  check('the wrong token is in no log line or window URL', !app.logs.join('\n').includes('w'.repeat(64)) && !app.win.loads.join('').includes('w'.repeat(64)));
  await stopAndVerify(app, 'after stop', port);
  return app;
}

async function failSecond() {
  const first = makeApp();
  check('the first app starts', (await first.startServices()).ok === true);
  await first.backend.loadUi(first.ctx);
  const port = first.runtime.port;
  const firstPids = spawned.filter((s) => !s.args.includes('desktop_migrate')).map((s) => s.pid); // migrate has ended, as it should
  const second = makeApp();
  const t0 = Date.now();
  const res = await second.startServices();
  await second.backend.loadUi(second.ctx);
  check('a second app on the same data: its server refuses, and the wait ends early',
    res.ok === true && Date.now() - t0 < 20000, `${Date.now() - t0}ms`);
  console.log(`        (window: ${shown(second.win).replace(RUN, '<run>')})`);
  check('the window shows the server\'s own sentence', /stopped while starting\. .*already running/.test(shown(second.win)), shown(second.win));
  check('the first app is untouched', firstPids.every(alive) && (await fetch(`http://127.0.0.1:${port}/`)).status === 200);
  await second.stop();
  await stopAndVerify(first, 'after stop', port);
  return first;
}

async function failPort() {
  const app = makeApp({ holdPort: true });
  const res = await app.startServices();
  const port = app.runtime.port;
  await app.backend.loadUi(app.ctx);
  console.log(`        (window: ${shown(app.win)})`);
  check('the port is taken by something else: one sentence, not a hang', res.ok === true && /Varic could not start: /.test(shown(app.win)), shown(app.win));
  check('the stranger\'s page was never loaded', !app.win.loads.includes(`http://127.0.0.1:${port}/`));
  await stopAndVerify(app, 'after stop', null);
  return app;
}

async function main() {
  console.log(`smoke: run dir ${RUN}${FAIL_MODE ? `   (--fail=${FAIL_MODE})` : ''}`);
  check('isolation: HOME and the app dir are inside the run dir', os.homedir() === dirs.home && APP_DIR.startsWith(RUN + path.sep) && DATA_DIR.startsWith(RUN + path.sep));
  // Node exits quietly when nothing is pending but a promise; the teardown below must run.
  const keepAlive = setInterval(() => {}, 1000);
  try {
    if (FAIL_MODE !== 'migrate') setUpRepoAndStub();
    if (FAIL_MODE === 'migrate') await failMigrate();
    else if (FAIL_MODE === 'token') await failToken();
    else if (FAIL_MODE === 'second') await failSecond();
    else if (FAIL_MODE === 'port') await failPort();
    else if (FAIL_MODE === 'newer') await install.failNewer({ makeApp, check, spawned, python, dataDir: DATA_DIR, shown });
    else await journey();
  } catch (e) {
    check('the smoke ran to the end', false, e && e.stack);
  } finally {
    // Whatever happened above: nothing this run started may outlive it.
    const pids = descendants(spawned.map((s) => s.pid)).filter(alive);
    for (const pid of pids) { try { process.kill(pid, 'SIGTERM'); } catch { /* gone */ } }
    let left = await goneWithin(pids, 6000);
    for (const pid of left) { try { process.kill(pid, 'SIGKILL'); } catch { /* gone */ } }
    left = await goneWithin(left, 3000);
    check('teardown: no process of this run is left', left.length === 0, `left: ${left}`);
    const ports = [...new Set(spawned.map((s) => Number(s.env.VARIC_PORT)).filter(Boolean))];
    const open = [];
    for (const p of ports) if (await listening(p)) open.push(p);
    check(`teardown: none of its ports is open (${ports.join(', ') || 'none used'})`, open.length === 0, `open: ${open}`);
    // The runner's scratch outside TMPDIR is named by VARIC_TAG, which only this run used.
    for (const name of fs.readdirSync('/tmp')) {
      if (name.startsWith('varic-') && name.includes(TAG)) fs.rmSync(path.join('/tmp', name), { recursive: true, force: true });
    }
    if (RESOURCES) fs.rmSync(path.dirname(dirs.bin), { recursive: true, force: true }); // the stand-in CLIs
    if (!keep) fs.rmSync(RUN, { recursive: true, force: true });
    clearInterval(keepAlive);
  }
  console.log(`\n==== ${passed} passed, ${failed} failed ====`);
  process.exit(failed ? 1 : 0);
}

main();
