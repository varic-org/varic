// The backend: how the app starts the Django backend, and what it does when a
// start goes wrong. No Electron, no Python: `migrate` is a fake child, the server is a
// small HTTP stand-in on 127.0.0.1, the window is a recorder. Everything on disk is under
// os.tmpdir().
const { test } = require('node:test');
const assert = require('node:assert');
const fs = require('fs');
const os = require('os');
const path = require('path');

const django = require('../lib/backend/django');
const { pendingToken } = require('../lib/ipc-connect');
const { secretPath } = require('../lib/backend/install-secret');
const {
  ALLOWED, HOST_TOKEN, SHELL, UI, fakeMigrate, fakeSafeStorage, fakeWin, makeCtx, prepared,
  shown, signInOk, started,
} = require('./backend_django_kit');

// ── argv and the environment ────────────────────────────────────────────────

test('migrate and the server are started with exactly the contract\'s argv, from services/backend', async () => {
  const ctx = makeCtx();
  const migrate = await prepared(ctx);
  const backendDir = path.resolve(__dirname, '..', '..', '..', 'services', 'backend');
  assert.equal(migrate.calls.length, 1);
  assert.equal(migrate.calls[0].command, '/venv/bin/python');
  assert.deepEqual(migrate.calls[0].args, ['manage.py', 'desktop_migrate']);
  assert.equal(migrate.calls[0].opts.cwd, backendDir);
  // migrate opens the database, so its folder must exist by then — owner-only.
  assert.equal(fs.statSync(path.join(ctx.dataDir, 'backend')).mode & 0o777, 0o700);

  const { serverSpec, runnerSpecs } = django.buildSpecs(ctx, { port: 54321 });
  assert.equal(serverSpec.command, '/venv/bin/python');
  assert.deepEqual(serverSpec.args, ['-m', 'proc_core.tether', 'gunicorn', '-c', 'config/gunicorn_desktop.py', 'config.wsgi']);
  assert.equal(serverSpec.cwd, backendDir);
  assert.deepEqual(runnerSpecs, []);
});

// The hosted server's shared voice/feedback token: the server sends it as X-Voice-Token when
// it forwards in-app feedback. It is for the server alone.
test('the voice token reaches the server and migrate only, is never logged, and is left out when there is none', async () => {
  const ctx = makeCtx();
  await prepared(ctx);
  const { serverSpec } = django.buildSpecs(ctx, { port: 54321 });
  assert.equal(serverSpec.env.VOICE_TOKEN, 'voice-BAKED-token');
  assert.ok(!serverSpec.args.join(' ').includes('voice-BAKED-token'), 'never argv');
  assert.ok(!ctx.logs.join('\n').includes('voice-BAKED-token'));
  const { boxSpec } = require('../lib/backend/children');
  const box = boxSpec({ env: { ...SHELL }, python: 'p', servicesDir: '/s', appDir: '/a', port: 1, boxToken: 'b'.repeat(64), hostToken: HOST_TOKEN });
  assert.equal('VOICE_TOKEN' in box.env, false, 'the box agent runs setup commands');
  const traced = boxSpec({ env: { ...SHELL, OTEL_EXPORTER_OTLP_ENDPOINT: 'http://127.0.0.1:4318', OTELX: 'no' }, python: 'p', servicesDir: '/s', appDir: '/a', port: 1, boxToken: 'b'.repeat(64), hostToken: HOST_TOKEN });
  assert.equal(traced.env.OTEL_EXPORTER_OTLP_ENDPOINT, 'http://127.0.0.1:4318', 'the box exports agent traces');
  assert.equal('OTELX' in traced.env, false);
  const none = makeCtx({ voiceToken: '' });
  await prepared(none);
  assert.equal('VOICE_TOKEN' in django.buildSpecs(none, { port: 54321 }).serverSpec.env, false);
  assert.equal('VOICE_TOKEN_ORIGIN' in django.buildSpecs(none, { port: 54321 }).serverSpec.env, false);
  // The personal backend talks to the build's default origin whichever team server is chosen.
  for (const apiUrl of ['https://varic.acme.com', null]) {
    const other = makeCtx({ apiUrl });
    await prepared(other);
    const { env } = django.buildSpecs(other, { port: 54321 }).serverSpec;
    assert.deepEqual([env.VOICE_TOKEN_ORIGIN, env.VARIC_URL], ['https://hosted.example.test', 'https://hosted.example.test'], String(apiUrl));
  }
});

test('the server env is an allowlist: nothing else from the shell reaches migrate', async () => {
  const ctx = makeCtx();
  const migrate = await prepared(ctx);
  const env = migrate.calls[0].opts.env;
  assert.deepEqual(Object.keys(env).sort(), ALLOWED);
  assert.equal(env.PATH, SHELL.PATH);
  assert.equal(env.HOME, SHELL.HOME);
  assert.equal(env.DJANGO_SETTINGS_MODULE, 'config.settings_desktop');
  assert.equal(env.PYTHONPATH, path.resolve(__dirname, '..', '..', '..', 'services'));
  assert.equal(env.VARIC_DATA_DIR, path.join(ctx.dataDir, 'backend'));
  assert.equal(env.VARIC_FRONTEND_DIST, path.resolve(__dirname, '..', '..', 'frontend', 'dist'));
  assert.equal(env.VARIC_UI_CACHE_DIR, ctx.uiCacheDir);
  assert.deepEqual(['VARIC_HOSTED_NODE', 'VARIC_HOSTED_NODE_IS_ELECTRON', 'VARIC_HOSTED_MONGODB_DIR'].map((k) => env[k]),
    [process.execPath, '1', path.join(ctx.dataDir, 'backend', 'hosted', `mongodb-${require('../lib/hosted').MONGODB.version}`)]);
  // What the server is told about the shell: the hosted origin (feedback is forwarded
  // there), and the version and contract a cached UI bundle must match to be served.
  assert.equal(env.VARIC_URL, 'https://hosted.example.test');
  assert.equal(env.VARIC_SHELL_VERSION, '9.8.7');
  // The hosted server's voice/feedback token is the BUILD's (ctx), never the launching shell's.
  assert.equal(env.VOICE_TOKEN, 'voice-BAKED-token');
  // And whose it is: the server forwards it only to that origin (settings_desktop.py).
  assert.equal(env.VOICE_TOKEN_ORIGIN, 'https://hosted.example.test');
  // A source run names no Chromium of its own; a packaged app does (backend_packaged.test.js).
  assert.equal('PLAYWRIGHT_BROWSERS_PATH' in env, false);
  assert.match(env.VARIC_INSTALL_SECRET, /^[0-9a-f]{64}$/);
  for (const value of Object.values(env)) {
    assert.ok(!/SHELL|from-the-shell|other-host|proxy/.test(value), `leaked from the shell: ${value}`);
  }
  // migrate serves nothing: it is never told the token the server will answer to.
  assert.notEqual(env.VARIC_HOST_TOKEN, HOST_TOKEN);
  assert.match(env.VARIC_HOST_TOKEN, /^[0-9a-f]{64}$/);
});

test('the server env is the same allowlist when the app\'s own process.env is full of secrets', async () => {
  const ctx = makeCtx();
  await prepared(ctx);
  const planted = { ANTHROPIC_API_KEY: 'sk-ant-PLANTED', SOME_HOST_TOKEN: 'PLANTED', SOME_OAUTH_TOKENS: 'PLANTED', CLAUDE_CODE_OAUTH_TOKEN: 'PLANTED' };
  const before = { ...process.env };
  Object.assign(process.env, planted);
  let spec;
  try {
    spec = django.buildSpecs(ctx, { port: 54321 }).serverSpec;
  } finally {
    for (const k of Object.keys(planted)) { if (k in before) process.env[k] = before[k]; else delete process.env[k]; }
  }
  assert.deepEqual(Object.keys(spec.env).filter((k) => !ALLOWED.includes(k)), []);
  assert.ok(!JSON.stringify(spec.env).includes('PLANTED'));
  assert.equal(spec.env.VARIC_PORT, '54321');
  assert.equal(spec.env.VARIC_HOST_TOKEN, HOST_TOKEN);
});

test('the server finds `claude` where the box agent and the runners do: the bundled CLI first', async () => {
  const ctx = makeCtx();
  await prepared(ctx);
  const bin = fs.mkdtempSync(path.join(os.tmpdir(), 'varic-cli-bin-'));
  const before = { cli: process.env.VARIC_CLI_BIN_DIR, path: process.env.PATH };
  process.env.VARIC_CLI_BIN_DIR = bin;
  process.env.PATH = '/usr/local/bin:/usr/bin';
  try {
    const { env } = django.buildSpecs(ctx, { port: 54321 }).serverSpec;
    const { boxSpec } = require('../lib/backend/children');
    const hostenv = require('../lib/hostenv');
    const box = boxSpec({ env: process.env, python: 'p', servicesDir: 's', appDir: 'a', port: 1, boxToken: 'b', hostToken: 'h', claudeBinDir: hostenv.claudeBinDir(false), userPathDeps: hostenv.userPathDeps(false) });
    assert.equal(env.PATH.split(':')[0], bin);
    assert.equal(env.PATH, box.env.PATH);
  } finally {
    if (before.cli === undefined) delete process.env.VARIC_CLI_BIN_DIR; else process.env.VARIC_CLI_BIN_DIR = before.cli;
    process.env.PATH = before.path;
    fs.rmSync(bin, { recursive: true, force: true });
  }
});

test('the install secret and the host token are in the env only: never argv, a log line, or process.env', async () => {
  const ctx = makeCtx();
  const migrate = await prepared(ctx);
  const spec = django.buildSpecs(ctx, { port: 54321 }).serverSpec;
  const secret = spec.env.VARIC_INSTALL_SECRET;
  assert.equal(secret, migrate.calls[0].opts.env.VARIC_INSTALL_SECRET, 'one secret for migrate and the server');
  const argv = JSON.stringify([spec.command, spec.args, migrate.calls[0].command, migrate.calls[0].args]);
  for (const value of [secret, HOST_TOKEN, migrate.calls[0].opts.env.VARIC_HOST_TOKEN]) {
    assert.ok(!argv.includes(value));
    assert.ok(!ctx.logs.join('\n').includes(value));
    assert.ok(!JSON.stringify(process.env).includes(value), 'the runners inherit process.env');
    assert.ok(!ctx.win.loads.join('\n').includes(value));
  }
  assert.ok(!fs.readFileSync(secretPath(ctx.dataDir), 'utf8').includes(secret));
});

// ── a start that must not happen ────────────────────────────────────────────

async function refused(ctx, pattern, { env = SHELL, migrate = fakeMigrate() } = {}) {
  const res = await django.prepare(ctx, { env, spawnFn: migrate.spawnFn, timeoutMs: 50 });
  assert.equal(res.ok, false);
  assert.match(res.error, pattern);
  assert.ok(!res.error.includes('\n'), 'one sentence');
  assert.ok(shown(ctx.win).includes(res.error.replace(/&/g, '&amp;').replace(/"/g, '&quot;')), 'the window shows it');
  assert.ok(ctx.logs.some((l) => l.includes(res.error)), 'the log has it');
  return migrate;
}

test('a failed migrate stops the start: one sentence in the window, stderr in the log', async () => {
  const ctx = makeCtx();
  await refused(ctx, /preparing its local database failed/, {
    migrate: fakeMigrate({ code: 1, stderr: 'django.db.utils.OperationalError: no such table: x\n' }),
  });
  assert.ok(ctx.logs.some((l) => l.includes('[migrate] django.db.utils.OperationalError')));
  // The window showed it was starting, then why it did not.
  assert.ok(decodeURIComponent(ctx.win.loads[0]).includes('aria-label="Varic is loading"'));
  assert.equal(django.state.secret, null, 'no secret is kept from a start that failed');
});

test('a second start while the first is still migrating is turned away, and migrates nothing', async () => {
  const ctx = makeCtx();
  const migrate = fakeMigrate();
  const first = django.prepare(ctx, { env: SHELL, spawnFn: migrate.spawnFn });
  assert.deepEqual(await django.prepare(ctx, { env: SHELL, spawnFn: migrate.spawnFn }), { ok: false, error: 'Varic is already starting.' });
  assert.deepEqual(await first, { ok: true });
  assert.equal(migrate.calls.length, 1);
  assert.ok(!shown(ctx.win).includes('already starting'), 'the window is not told a start failed');
});

test('a python that is not there is the same failure, not a crash', async () => {
  const ctx = makeCtx();
  await refused(ctx, /preparing its local database failed/, { migrate: fakeMigrate({ error: 'spawn /nope/python ENOENT' }) });
  assert.ok(ctx.logs.some((l) => l.includes('ENOENT')));
});

test('a migrate that hangs is killed at the timeout and said so', async () => {
  const ctx = makeCtx();
  const migrate = await refused(ctx, /took longer than three minutes/, { migrate: fakeMigrate({ hang: true }) });
  assert.equal(migrate.calls[0].proc.killedWith, 'SIGKILL');
});

test('no VARIC_BACKEND_PYTHON: refused before anything is spawned or written', async () => {
  const ctx = makeCtx();
  const { VARIC_BACKEND_PYTHON: _drop, ...env } = SHELL;
  const migrate = await refused(ctx, /VARIC_BACKEND_PYTHON is not set/, { env });
  assert.equal(migrate.calls.length, 0);
  assert.deepEqual(fs.readdirSync(ctx.dataDir), []);
});

test('a data folder that is not this backend\'s own is refused', async () => {
  // An older app's, and a server's folder from before personal data had its own.
  for (const name of ['varic-desktop-dev', 'varic-desktop', 'varic-desktop-backend', 'varic-desktop-dev-backend/s-000000000000']) {
    const migrate = await refused(makeCtx({ dataDir: path.join(os.tmpdir(), name) }), /keeps its data in this computer's own folder/);
    assert.equal(migrate.calls.length, 0);
  }
});

test('an existing database with no install secret: refused, no migrate, no new secret', async () => {
  const ctx = makeCtx();
  fs.mkdirSync(path.join(ctx.dataDir, 'backend'));
  fs.writeFileSync(path.join(ctx.dataDir, 'backend', 'varic.sqlite3'), 'db');
  const migrate = await refused(ctx, /is missing, and the data in/);
  assert.equal(migrate.calls.length, 0);
  assert.ok(!fs.existsSync(secretPath(ctx.dataDir)));
});

test('no OS encryption: refused, no migrate', async () => {
  const migrate = await refused(makeCtx({ safeStorage: fakeSafeStorage(false) }), /keychain is unavailable/);
  assert.equal(migrate.calls.length, 0);
});

// ── the window ──────────────────────────────────────────────────────────────

test('ready, signed in, cookies in the window, then the UI is loaded — in that order', async () => {
  const { ctx, server } = await started({ 'GET /': () => [200, UI], 'POST /api/devtools/auth/local-session/': signInOk });
  try {
    await django.loadUi(ctx);
    assert.equal(ctx.win.loads[ctx.win.loads.length - 1], `${server.baseUrl}/`);
    assert.deepEqual(ctx.win.cookies.map((c) => [c.name, c.value, c.httpOnly, c.sameSite, c.url, 'expirationDate' in c]), [
      ['sessionid', 'SESS1', true, 'lax', `${server.baseUrl}/`, false],
      ['csrftoken', 'CSRF1', false, 'lax', `${server.baseUrl}/`, false],
    ]);
    assert.deepEqual(ctx.win.removed.map((r) => r[1]), ['sessionid', 'csrftoken']);
    assert.ok(!ctx.logs.join('\n').includes('SESS1'));
  } finally { await server.close(); }
});

test('a refused sign-in ends as one sentence, and the UI is never loaded', async () => {
  const { ctx, server } = await started({ 'GET /': () => [200, UI], 'POST /api/devtools/auth/local-session/': () => [403, { detail: 'Forbidden' }] });
  try {
    await django.loadUi(ctx);
    assert.match(shown(ctx.win), /refused the app's sign-in \(HTTP 403\)/);
    assert.ok(!ctx.win.loads.includes(`${server.baseUrl}/`));
    assert.deepEqual(ctx.win.cookies, []);
    assert.ok(!shown(ctx.win).includes(HOST_TOKEN));
  } finally { await server.close(); }
});

test('a server that exits while starting ends the wait at once, in its own words', async () => {
  const { ctx, server } = await started({});
  await server.close();
  ctx.supervisor.server = {
    status: 'exited',
    logs: [
      { stream: 'stderr', line: 'Varic is already running on /x (process 42). Quit that one before starting another.' },
      { stream: 'stderr', line: 'Fatal Python error: _enter_buffered_busy: could not acquire lock' },
      { stream: 'stderr', line: '  <no Python frame>' },
      { stream: 'stderr', line: '[supervisor] backend exited (code=null signal=SIGABRT)' },
    ],
  };
  const t0 = Date.now();
  await django.loadUi(ctx);
  assert.ok(Date.now() - t0 < 2000, 'did not wait out the readiness budget');
  assert.match(shown(ctx.win), /local server stopped while starting\. Varic is already running on \/x \(process 42\)/);
});

test('a server that exits with only log lines to its name is not quoted in the window', async () => {
  const { ctx, server } = await started({});
  await server.close();
  ctx.supervisor.server = { status: 'exited', logs: [{ stream: 'stderr', line: "[ERROR] Connection in use: ('127.0.0.1', 5000)" }] };
  await django.loadUi(ctx);
  assert.match(shown(ctx.win), /local server stopped while starting\. The log has the reason\./);
});

test('a server that never serves the UI ends as one sentence, not a blank window', async () => {
  const { ctx, server } = await started({ 'GET /': () => [503, 'frontend not built'] });
  try {
    await django.loadUi(ctx, { attempts: 3, intervalMs: 5 });
    assert.match(shown(ctx.win), /did not become ready/);
  } finally { await server.close(); }
});

test('a failed start is still what the window shows when it is reopened', async () => {
  const ctx = makeCtx();
  await django.prepare(ctx, { env: SHELL, spawnFn: fakeMigrate({ code: 1 }).spawnFn });
  ctx.win = fakeWin();
  await django.loadUi(ctx);
  assert.match(shown(ctx.win), /preparing its local database failed/);
});

// ── runners ────────────────────────────────────────────────────────────────

test('afterStart starts one runner per project the server lists, through runnerSpawn', async () => {
  const repo = fs.mkdtempSync(path.join(os.tmpdir(), 'varic-django-repo-'));
  const { ctx, server } = await started({
    'GET /': () => [200, UI],
    'GET /api/devtools/host/local-projects/': (req) => (req.headers['x-varic-host-token'] === HOST_TOKEN
      ? [200, [
        { id: 3, repo_path: repo, runner_token: 'rt-3' },
        { id: 4, repo_path: path.join(repo, 'gone'), runner_token: 'rt-4' },
        { id: 5, repo_path: '', runner_token: 'rt-5' },
      ]]
      : [403, { detail: 'Forbidden' }]),
  });
  try {
    assert.deepEqual(await django.afterStart(ctx), { ok: true });
    assert.deepEqual(ctx.supervisor.added.map((a) => a.id), [3], 'a folder that is gone gets no runner');
    const spec = ctx.supervisor.added[0].spec;
    assert.deepEqual(spec.args, ['-m', 'proc_core.tether', 'runner.main', 'start', '--token', 'rt-3', '--base-url', server.baseUrl, '--max-concurrency', '2']);
    assert.equal(spec.args[1], 'proc_core.tether');
    assert.equal(spec.env.VARIC_LOCAL_REPO, repo);
    assert.ok(!('VARIC_INSTALL_SECRET' in spec.env) && !('VARIC_HOST_TOKEN' in spec.env), 'the runner runs the repo\'s code');
    assert.ok(ctx.logs.some((l) => /project 4: its folder .* is not there/.test(l)));
    assert.ok(!ctx.logs.join('\n').includes('rt-'));
  } finally { await server.close(); }
});

test('a model credential in the app\'s own environment never reaches a runner', async () => {
  const ambient = { ANTHROPIC_API_KEY: 'sk-ant-AMBIENT', ANTHROPIC_AUTH_TOKEN: 'AMBIENT-auth', ANTHROPIC_BASE_URL: 'http://ambient.invalid', CLAUDE_CODE_OAUTH_TOKEN: 'AMBIENT-oauth' };
  const repo = fs.mkdtempSync(path.join(os.tmpdir(), 'varic-django-repo-'));
  const { ctx, server } = await started({
    'GET /': () => [200, UI],
    'GET /api/devtools/host/local-projects/': () => [200, [{ id: 3, repo_path: repo, runner_token: 'rt-3' }]],
  });
  const before = { ...process.env };
  Object.assign(process.env, ambient);
  try {
    assert.deepEqual(await django.afterStart(ctx), { ok: true });
    const env = ctx.supervisor.added[0].spec.env;
    for (const name of Object.keys(ambient)) assert.ok(!(name in env), `${name} reached the runner`);
    assert.ok(!Object.values(env).some((v) => /AMBIENT|ambient/.test(v)));
    assert.equal(env.VARIC_LOCAL_REPO, repo);
  } finally {
    for (const name of Object.keys(ambient)) { if (name in before) process.env[name] = before[name]; else delete process.env[name]; }
    await server.close();
  }
});

test('afterStart with a refused host route starts nothing and does not throw', async () => {
  const { ctx, server } = await started({ 'GET /': () => [200, UI] });
  try {
    assert.deepEqual(await django.afterStart(ctx), { ok: false });
    assert.deepEqual(ctx.supervisor.added, []);
    assert.ok(ctx.logs.some((l) => l.includes('could not list local projects')));
  } finally { await server.close(); }
});

// ── the three swapped IPC bodies ────────────────────────────────────────────

function gitRepo() {
  const repo = fs.mkdtempSync(path.join(os.tmpdir(), 'varic-django-repo-'));
  require('child_process').execFileSync('git', ['init', '-q', repo], { env: { PATH: process.env.PATH, HOME: repo, GIT_CONFIG_NOSYSTEM: '1' } });
  return repo;
}

test('add-project: create as the signed-in user, store the captured token, start the runner', async () => {
  const repo = gitRepo();
  pendingToken.set('tok-CAPTURED');
  const { ctx, server } = await started({
    'POST /api/devtools/auth/local-session/': signInOk,
    'POST /api/devtools/projects/': () => [200, { id: 7, name: 'p' }],
    'PUT /api/devtools/projects/7/credentials/': () => [200, { subscription_set: true }],
    'GET /api/devtools/host/local-projects/': () => [200, [{ id: 7, repo_path: repo, runner_token: 'rt-7' }]],
  });
  try {
    const res = await django.ipc.addProject(ctx, { name: 'p', folderPath: repo, harness_id: 'claude', rulebook_enabled: false, oauth_token: 'tok-PASTED' });
    assert.deepEqual(res, { ok: true, project: { id: 7, name: 'p' }, warning: undefined, warning_kind: undefined });
    const create = server.seen.find((r) => r.method === 'POST' && r.url === '/api/devtools/projects/');
    assert.deepEqual(JSON.parse(create.body), { name: 'p', repo_path: repo, harness_id: 'claude', rulebook_enabled: false });
    assert.equal(create.headers.cookie, 'sessionid=SESS1; csrftoken=CSRF1');
    assert.equal(create.headers['x-csrftoken'], 'CSRF1');
    assert.equal(create.headers.origin, server.baseUrl);
    const put = server.seen.find((r) => r.method === 'PUT');
    assert.deepEqual(JSON.parse(put.body), { claude_oauth_token: 'tok-CAPTURED' }, 'the captured token wins over the pasted one');
    assert.deepEqual(ctx.supervisor.added.map((a) => a.id), [7]);
    assert.equal(pendingToken.has(), false);
    assert.deepEqual(fs.readdirSync(ctx.dataDir).sort(), ['backend', 'backend-install.enc'], 'nothing is sealed per project');
    assert.ok(!ctx.logs.join('\n').includes('tok-'));
  } finally { pendingToken.clear(); await server.close(); }
});

test('add-project: a refused create gives the captured token back and starts nothing', async () => {
  const repo = gitRepo();
  pendingToken.set('tok-CAPTURED');
  const { ctx, server } = await started({
    'POST /api/devtools/auth/local-session/': signInOk,
    'POST /api/devtools/projects/': () => [400, { detail: 'Invalid harness_id: nope' }],
  });
  try {
    const res = await django.ipc.addProject(ctx, { folderPath: repo });
    assert.deepEqual(res, { ok: false, error: 'create failed: HTTP 400 — Invalid harness_id: nope' });
    assert.equal(pendingToken.take(), 'tok-CAPTURED');
    assert.deepEqual(ctx.supervisor.added, []);
  } finally { pendingToken.clear(); await server.close(); }
});

test('add-project with a workspace_id creates the project IN that workspace and keeps the captured token for it, never the project (R616)', async () => {
  const repo = gitRepo();
  pendingToken.set('tok-CAPTURED');
  const { ctx, server } = await started({
    'POST /api/devtools/auth/local-session/': signInOk,
    'POST /api/devtools/projects/': () => [200, { id: 7, name: 'p' }],
    'PUT /api/devtools/workspaces/3/ai-keys/': () => [200, { keys: [{ provider: 'subscription', label: 'Claude subscription' }] }],
    'GET /api/devtools/host/local-projects/': () => [200, [{ id: 7, repo_path: repo, runner_token: 'rt-7' }]],
  });
  try {
    const res = await django.ipc.addProject(ctx, { name: 'p', folderPath: repo, harness_id: 'claude', workspace_id: 3 });
    assert.deepEqual(res, { ok: true, project: { id: 7, name: 'p' }, warning: undefined, warning_kind: undefined });
    const puts = server.seen.filter((r) => r.method === 'PUT');
    assert.deepEqual(puts.map((r) => [r.url, JSON.parse(r.body)]), [['/api/devtools/workspaces/3/ai-keys/', { keys: { subscription: 'tok-CAPTURED' } }]]);
    const create = server.seen.find((r) => r.method === 'POST' && r.url === '/api/devtools/projects/');
    assert.equal(JSON.parse(create.body).workspace_id, 3, 'the key and the project share one workspace');
    assert.equal(pendingToken.has(), false);
  } finally { pendingToken.clear(); await server.close(); }
});

// The page's rule for a pasted key (createExtras.ts: a workspace refusal lands it on the project,
// said in workspaceScopeCaveat's words) is the shell's for a sign-in: the same choice never has
// two outcomes, and a finished sign-in is never burned.
test('add-project with a workspace_id: a workspace refusal lands the sign-in on the project, said as the page says it', async () => {
  const repo = gitRepo();
  pendingToken.set('tok-CAPTURED');
  const { ctx, server } = await started({
    'POST /api/devtools/auth/local-session/': signInOk,
    'POST /api/devtools/projects/': () => [200, { id: 7, name: 'p' }],
    'PUT /api/devtools/workspaces/3/ai-keys/': () => [400, { detail: 'This server does not store Claude subscription tokens.' }],
    'PUT /api/devtools/projects/7/credentials/': () => [200, { subscription_set: true }],
    'GET /api/devtools/host/local-projects/': () => [200, [{ id: 7, repo_path: repo, runner_token: 'rt-7' }]],
  });
  try {
    const res = await django.ipc.addProject(ctx, { name: 'p', folderPath: repo, harness_id: 'claude', workspace_id: 3 });
    assert.equal(res.ok, true);
    assert.equal(res.warning_kind, 'credential');
    assert.equal(res.warning, 'Saved for this project only — the workspace write failed: HTTP 400 — This server does not store Claude subscription tokens.');
    const onProject = server.seen.find((r) => r.url === '/api/devtools/projects/7/credentials/');
    assert.deepEqual(JSON.parse(onProject.body), { claude_oauth_token: 'tok-CAPTURED' }, 'the sign-in is kept, on the project');
  } finally { pendingToken.clear(); await server.close(); }
});

test('add-project with a workspace_id: refused on both, it says to connect again', async () => {
  const repo = gitRepo();
  pendingToken.set('tok-CAPTURED');
  const { ctx, server } = await started({
    'POST /api/devtools/auth/local-session/': signInOk,
    'POST /api/devtools/projects/': () => [200, { id: 7, name: 'p' }],
    'PUT /api/devtools/workspaces/3/ai-keys/': () => [500, {}],
    'PUT /api/devtools/projects/7/credentials/': () => [500, {}],
    'GET /api/devtools/host/local-projects/': () => [200, [{ id: 7, repo_path: repo, runner_token: 'rt-7' }]],
  });
  try {
    const res = await django.ipc.addProject(ctx, { name: 'p', folderPath: repo, harness_id: 'claude', workspace_id: 3 });
    assert.equal(res.warning_kind, 'credential');
    assert.match(res.warning, /subscription token was not saved \(The token was not saved: HTTP 500\)\. Connect Claude again/);
  } finally { pendingToken.clear(); await server.close(); }
});

test('add-project refuses a folder that is not a repo before it calls anything', async () => {
  const { ctx, server } = await started({});
  try {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'varic-django-plain-'));
    assert.deepEqual(await django.ipc.addProject(ctx, { folderPath: dir }), { ok: false, error: 'Not a git repository.' });
    assert.deepEqual(await django.ipc.addProject(ctx, {}), { ok: false, error: 'No folder selected.' });
    assert.deepEqual(server.seen, []);
  } finally { await server.close(); }
});

test('set-project-token: stored means live; refused or not stored is an error, never a tick', async () => {
  let answer = [200, { subscription_set: true }];
  const { ctx, server } = await started({
    'POST /api/devtools/auth/local-session/': signInOk,
    'PUT /api/devtools/projects/7/credentials/': () => answer,
  });
  try {
    assert.deepEqual(await django.ipc.setProjectToken(ctx, { projectId: '7', oauth_token: ' tok-A ' }), { ok: true, live: true });
    assert.deepEqual(JSON.parse(server.seen[server.seen.length - 1].body), { claude_oauth_token: 'tok-A' });
    answer = [200, { subscription_set: false }];
    assert.equal((await django.ipc.setProjectToken(ctx, { projectId: 7, oauth_token: 'tok-A' })).ok, false);
    answer = [409, { detail: 'not here' }];
    assert.deepEqual(await django.ipc.setProjectToken(ctx, { projectId: 7, oauth_token: 'tok-A' }),
      { ok: false, error: 'The token was not saved: HTTP 409 — not here' });
    assert.deepEqual(await django.ipc.setProjectToken(ctx, { projectId: '../x', oauth_token: 'tok-A' }), { ok: false, error: 'Invalid projectId.' });
    assert.deepEqual(await django.ipc.setProjectToken(ctx, { projectId: 7, oauth_token: '  ' }), { ok: false, error: 'Claude subscription token required.' });
    assert.equal(server.seen.filter((r) => r.url.endsWith('/local-session/')).length, 1, 'one sign-in is reused');
  } finally { await server.close(); }
});

test('generate/cancel-subscription-token validate the id before they start anything', async () => {
  const ctx = makeCtx();
  assert.deepEqual(await django.ipc.generateSubscriptionToken(ctx, { projectId: 0 }), { ok: false, error: 'Invalid projectId.' });
  assert.deepEqual(await django.ipc.generateSubscriptionToken(ctx, { projectId: 3 }), { ok: false, error: 'Services not running.' });
  assert.deepEqual(await django.ipc.cancelSubscriptionToken(ctx, { projectId: 3 }), { ok: true });
});
