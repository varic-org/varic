// The backend in a PACKAGED app: where its data goes, where
// its Python, code and UI come from, and that the bundle holds what it imports and nothing
// it must not. No Electron, no Python: `process.resourcesPath` is a temp dir laid out the
// way package.json's extraResources lays it out.
const { test } = require('node:test');
const assert = require('node:assert');
const fs = require('fs');
const os = require('os');
const path = require('path');

const django = require('../lib/backend/django');
const { applyDevProfile, serverDir, useServerProfile } = require('../lib/devdata');
const { entries, matcher, packed } = require('../scripts/assemble_resources');
const { SHELL, fakeMigrate, makeCtx, shown } = require('./backend_django_kit');

const REAL = path.join('/Users/someone/Library/Application Support', 'varic-desktop');

function fakeApp() {
  const paths = { userData: REAL };
  return { isPackaged: true, paths, getPath: (k) => paths[k], setPath: (k, v) => { paths[k] = v; } };
}

// ── where its data goes ─────────────────────────────────────────────────────

// The installed app's plain dir is where a build from before this backend kept its data.
test('a packaged build keeps its data beside the installed app\'s plain dir, never in it', () => {
  const app = fakeApp();
  const base = applyDevProfile({ app, env: {} });
  assert.equal(base, `${REAL}-backend`);
  const dir = useServerProfile(app, serverDir(base, 'https://varic.ai'));
  assert.ok(dir.startsWith(`${REAL}-backend-s-`), dir);
  assert.equal(app.paths.userData, dir);
  assert.equal(app.paths.sessionData, path.join(dir, 'session'));
});

// ── where its Python, code and UI come from ─────────────────────────────────

function resources(t, { python = true, server = true } = {}) {
  const root = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), 'varic-res-')));
  fs.mkdirSync(path.join(root, 'py', 'backend'), { recursive: true });
  fs.mkdirSync(path.join(root, 'py-runtime', 'bin'), { recursive: true });
  if (server) fs.writeFileSync(path.join(root, 'py', 'backend', 'manage.py'), '');
  if (python) fs.writeFileSync(path.join(root, 'py-runtime', 'bin', 'python3'), '');
  const before = process.resourcesPath;
  process.resourcesPath = root;
  t.after(() => { process.resourcesPath = before; });
  return root;
}

function packagedCtx() {
  const ctx = makeCtx({ packaged: true });
  const dataDir = path.join(path.dirname(path.dirname(ctx.dataDir)), 'varic-desktop-backend', 'personal');
  fs.mkdirSync(dataDir, { recursive: true });
  return Object.assign(ctx, { dataDir, uiCacheDir: path.join(dataDir, 'ui') });
}

const noUpdates = { scheduleOtaCheck() {}, scheduleShellUpdateCheck() {} };

test('packaged: Python, the code, the UI and the browser all come from the app\'s Resources', async (t) => {
  const root = resources(t);
  const ctx = packagedCtx();
  const migrate = fakeMigrate();
  // The shell names another Python and another PYTHONPATH: neither is used.
  assert.deepEqual(await django.prepare(ctx, { env: SHELL, spawnFn: migrate.spawnFn, updates: noUpdates }), { ok: true });
  const call = migrate.calls[0];
  assert.equal(call.command, path.join(root, 'py-runtime', 'bin', 'python3'));
  assert.equal(call.opts.cwd, path.join(root, 'py', 'backend'));
  assert.equal(call.opts.env.PYTHONPATH, path.join(root, 'py'));
  assert.equal(call.opts.env.VARIC_FRONTEND_DIST, path.join(root, 'py', 'frontend', 'dist'));
  assert.equal(call.opts.env.VARIC_DATA_DIR, path.join(ctx.dataDir, 'backend'));
  // Bytecode never lands in the signed bundle.
  assert.equal(call.opts.env.PYTHONPYCACHEPREFIX, path.join(ctx.dataDir, 'pycache'));
  const { serverSpec } = django.buildSpecs(ctx, { port: 54321 });
  assert.equal(serverSpec.command, path.join(root, 'py-runtime', 'bin', 'python3'));
  assert.equal(serverSpec.cwd, path.join(root, 'py', 'backend'));
  // The bundled CLIs are first on the server's PATH, and its Chromium is the bundle's.
  assert.equal(serverSpec.env.PYTHONPYCACHEPREFIX, path.join(ctx.dataDir, 'pycache'));
  assert.equal(serverSpec.env.PLAYWRIGHT_BROWSERS_PATH, path.join(root, 'pw-browsers'));
  assert.equal(serverSpec.env.PATH.split(':')[0], path.join(root, 'claude-cli', 'bin'));
  for (const value of [call.command, call.opts.cwd, call.opts.env.PYTHONPATH, call.opts.env.VARIC_FRONTEND_DIST]) {
    assert.ok(!value.startsWith(path.resolve(__dirname, '..', '..', '..')), `from the checkout: ${value}`);
  }
});

test('packaged: an app with no Python or no server of its own says so, and starts nothing', async (t) => {
  for (const missing of [{ python: false }, { server: false }]) {
    resources(t, missing);
    const ctx = packagedCtx();
    const migrate = fakeMigrate();
    const res = await django.prepare(ctx, { env: SHELL, spawnFn: migrate.spawnFn, updates: noUpdates });
    assert.match(res.error, /this copy of the app is incomplete/);
    assert.equal(migrate.calls.length, 0);
  }
});

// ── what the backend says about the data it was given ───────────────────────

const NEWER = 'Varic cannot start because its data was last used by a newer version of the app; install the newest Varic to open it (nothing was changed).';

test('data from a newer app: the window shows the backend\'s own sentence, whole', async () => {
  const ctx = makeCtx();
  const migrate = fakeMigrate({ code: 3, stderr: `${NEWER}\n` });
  const res = await django.prepare(ctx, { env: SHELL, spawnFn: migrate.spawnFn, updates: noUpdates });
  assert.deepEqual(res, { ok: false, error: NEWER });
  assert.ok(shown(ctx.win).includes(NEWER));
  assert.equal(django.state.secret, null);
});

test('a migration that merely failed is not quoted, whatever it printed', async () => {
  const ctx = makeCtx();
  const migrate = fakeMigrate({ code: 1, stderr: 'Varic said something on its way down\n' });
  const res = await django.prepare(ctx, { env: SHELL, spawnFn: migrate.spawnFn, updates: noUpdates });
  assert.match(res.error, /preparing its local database failed/);
});

test('the update checks are scheduled by a start that got through, and by no other', async () => {
  const calls = [];
  const updates = { scheduleOtaCheck: () => calls.push('ota'), scheduleShellUpdateCheck: () => calls.push('shell') };
  await django.prepare(makeCtx(), { env: SHELL, spawnFn: fakeMigrate({ code: 1 }).spawnFn, updates });
  assert.deepEqual(calls, []);
  assert.deepEqual(await django.prepare(makeCtx(), { env: SHELL, spawnFn: fakeMigrate().spawnFn, updates }), { ok: true });
  assert.deepEqual(calls, ['ota', 'shell']);
});

// ── what is in the bundle ───────────────────────────────────────────────────

const SERVICES = path.resolve(__dirname, '..', '..', '..', 'services');

test('the bundle carries every package the desktop backend, its box agent and its runner import', () => {
  const bundled = entries().map((e) => e.to);
  for (const name of ['backend', 'host_agent', 'runner', 'proc_core', 'llm_core', 'credentials_core', 'resolver_core', 'setup_core',
    'setup_engine', 'integrations', 'plans_core', 'lessons_core', 'knowledge_core', 'rulebook_core', 'frontend/dist']) {
    assert.ok(bundled.includes(`py/${name}`), `py/${name} is not in extraResources`);
  }
  assert.ok(bundled.includes('py-runtime'));
  assert.ok(bundled.includes('pw-browsers'), 'the Chromium the server is pointed at (PLAYWRIGHT_BROWSERS_PATH)');
  // Every `py/<name>` is a folder that exists: an entry for a service that was deleted
  // fails the build only at pack time, on the release machine.
  for (const e of entries().filter((x) => /^py\/[a-z_]+$/.test(x.to))) assert.ok(fs.existsSync(e.from), `${e.to} has no source`);
  // Flattened: `py/<name>` is `services/<name>`, so one PYTHONPATH serves both layouts.
  for (const e of entries().filter((x) => /^py\/[a-z_]+$/.test(x.to))) {
    assert.equal(e.from, path.join(SERVICES, path.basename(e.to)), e.to);
  }
});

// GET /api/version/ answers the release the backend finds two levels above itself
// (services/backend/core/release.py): Resources/VERSION for Resources/py/backend.
test('the bundle carries the release VERSION where the packaged backend looks for it', () => {
  const backend = entries().find((e) => e.to === 'py/backend');
  const version = entries().find((e) => e.to === 'VERSION');
  assert.ok(version, 'VERSION is not in extraResources');
  assert.equal(path.posix.dirname(path.posix.dirname(backend.to)), '.');
  assert.deepEqual(packed(version), ['']);
  const out = fs.mkdtempSync(path.join(os.tmpdir(), 'resources-'));
  require('../scripts/assemble_resources').assemble(out, { skip: entries().map((e) => e.to).filter((t) => t !== 'VERSION') });
  assert.equal(fs.readFileSync(path.join(out, 'VERSION'), 'utf8'), fs.readFileSync(version.from, 'utf8'));
  assert.equal(require('../package.json').version, fs.readFileSync(version.from, 'utf8').trim());
});

test('what the backend needs to boot is packed; tests, caches and local files are not', () => {
  const backend = entries().find((e) => e.to === 'py/backend');
  const files = packed(backend);
  for (const needed of ['manage.py', 'config/settings_desktop.py', 'config/gunicorn_desktop.py', 'config/wsgi.py',
    'core/schema_guard.py', 'core/management/commands/desktop_migrate.py', 'devtools/migrations/0001_initial.py']) {
    assert.ok(files.includes(needed), `${needed} is not packed`);
  }
  const never = files.filter((f) => /(^|\/)(tests|__pycache__|conformance)\/|(^|\/)test_[^/]*\.py$|\.pyc$|(^|\/)\.env|^Dockerfile|^requirements|\.sqlite3/.test(f));
  assert.deepEqual(never, []);
  // By rule and not by luck: a developer's real `.env` sits exactly here in a checkout.
  for (const local of ['.env', '.env.prod', 'devtools/.env.local', 'media/upload.png', 'varic.sqlite3-wal', 'Dockerfile.prod', 'core/tests/test_x.py']) {
    assert.equal(backend.packs(local), false, local);
  }
});

// The runner reads each reviewer's persona from `.claude/agents/<name>.md`, one or two
// folders above its own (`runner/main.py::_load_persona`). Without the file that stage is
// skipped: a ticket is delivered unreviewed.
test('the bundle carries the personas the runner reviews with, where the packaged runner looks', () => {
  const runner = entries().find((e) => e.to === 'py/runner');
  const agents = entries().find((e) => e.to === 'py/.claude/agents');
  assert.ok(agents, '.claude/agents is not in extraResources');
  assert.equal(agents.to, path.posix.join(path.posix.dirname(runner.to), '.claude', 'agents'), 'the personas are not one folder above the packaged runner');
  const files = packed(agents);
  for (const name of ['sherlock', 'bughunter', 'architect']) {
    assert.ok(files.includes(`${name}.md`), `${name}.md is not packed`);
    assert.ok(fs.readFileSync(path.join(agents.from, `${name}.md`), 'utf8').trim(), `${name}.md is empty`);
  }
});

// The rulebook scan runs on the box agent, which reads the auditor's persona from its own folder.
test('the bundle carries the auditor persona inside the box agent', () => {
  const agent = entries().find((e) => e.to === 'py/host_agent');
  assert.ok(packed(agent).includes('auditor.md'), 'host_agent/auditor.md is not packed');
});

test('the filter reads patterns the way electron-builder does', () => {
  const packs = matcher(['**/*', '!**/tests/**', '!**/test_*.py', '!**/_[!_]*.py']);
  assert.deepEqual(['a.py', 'x/y/a.py', '__init__.py', 'x/__init__.py', '.hidden'].map(packs), [true, true, true, true, true]);
  assert.deepEqual(['tests/a.py', 'x/tests/y/a.py', 'test_a.py', 'x/test_a.py', '_private.py', 'x/_private.py'].map(packs), [false, false, false, false, false, false]);
  assert.deepEqual(['a.md', 'x/a.md', 'a.txt'].map(matcher(['*.md'])), [true, false, false]);
});
