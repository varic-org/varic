// The backend: the local server going away after it started, and a stop that
// arrives before there is a server. The REAL Supervisor over children that are only event
// emitters; the rest is test/backend_django_kit.js.
const { test } = require('node:test');
const assert = require('node:assert');
const { EventEmitter } = require('events');
const fs = require('fs');
const os = require('os');
const path = require('path');

const django = require('../lib/backend/django');
const { Supervisor } = require('../lib/supervisor');
const { SHELL, UI, fakeMigrate, fakeWin, makeCtx, prepared, shown, signInOk, started } = require('./backend_django_kit');

// The REAL Supervisor over children that are only event emitters.
function realSupervisor() {
  const procs = [];
  const spawnFn = (command, args) => {
    const proc = new EventEmitter();
    proc.args = args;
    proc.kill = (sig) => { proc.killedWith = proc.killedWith || sig; setImmediate(() => proc.emit('exit', null, sig)); return true; };
    procs.push(proc);
    return proc;
  };
  const supervisor = new Supervisor({ serverSpec: { command: 'python', args: ['server'], env: {}, cwd: '/' }, spawnFn });
  supervisor.start();
  return { supervisor, procs };
}

// `listed` is what the server says its local projects are, and may change under the test.
async function running(ids = [3]) {
  const repo = fs.mkdtempSync(path.join(os.tmpdir(), 'varic-django-repo-'));
  const listed = { status: 200, rows: ids.map((id) => ({ id, repo_path: repo, runner_token: `rt-${id}` })) };
  const { ctx, server } = await started({
    'GET /': () => [200, UI],
    'GET /api/devtools/host/local-projects/': () => [listed.status, listed.rows],
  });
  const { supervisor, procs } = realSupervisor();
  ctx.supervisor = supervisor;
  assert.deepEqual(await django.afterStart(ctx), { ok: true });
  assert.equal(supervisor.snapshot().runners[3].status, 'up');
  return { ctx, server, supervisor, listed, procs, serverProc: procs[0], runnerProc: procs[1] };
}
const ticks = () => new Promise((r) => setTimeout(r, 20));

test('the server dying after startup stops its runners and says so, with a way to restart', async () => {
  const { ctx, server, supervisor, serverProc, runnerProc } = await running();
  try {
    serverProc.emit('exit', null, 'SIGKILL');
    await ticks();
    assert.equal(runnerProc.killedWith, 'SIGTERM', 'a runner must not go on polling a dead server');
    assert.equal(supervisor.snapshot().runners[3].status, 'down');
    assert.match(shown(ctx.win), /local server stopped unexpectedly.*Restart Varic to carry on\./);
    assert.match(shown(ctx.win), /<button[^>]*onclick="[^"]*window\.varic\.restart\(\)"/);
    // main.js's `start` answers `{ ok: true, ...runtime }` while its supervisor is set.
    const answer = { ok: true, ...ctx.runtime };
    assert.equal(answer.ok, false, '`start` must not report a dead server as started');
    assert.equal(answer.baseUrl, null);
    assert.match(answer.error, /stopped unexpectedly/);
    assert.deepEqual(await django.ipc.addProject(ctx, { folderPath: '/x' }), { ok: false, error: 'Services not running.' });
    // Reopened, the window still says it.
    ctx.win = fakeWin();
    await django.loadUi(ctx);
    assert.match(shown(ctx.win), /stopped unexpectedly/);
  } finally { await server.close(); }
});

test('a stop the app asked for is not a death: nothing is said, nothing else is stopped twice', async () => {
  const { ctx, server, supervisor } = await running();
  try {
    const before = ctx.win.loads.length;
    await supervisor.stop();
    await ticks();
    assert.equal(ctx.win.loads.length, before);
    assert.equal(django.state.failure, null);
    assert.equal(ctx.runtime.baseUrl, server.baseUrl, 'main.js clears its own descriptor on a stop');
  } finally { await server.close(); }
});

test('a stop while the database is still being prepared ends the start: migrate is terminated, nothing is kept', async () => {
  const ctx = makeCtx();
  const migrate = fakeMigrate({ hang: true });
  const starting = django.prepare(ctx, { env: SHELL, spawnFn: migrate.spawnFn });
  while (!migrate.calls.length) await ticks();
  django.cancelStart();
  const res = await starting;
  assert.deepEqual(res, { ok: false, error: 'Varic was stopped before it finished starting.' });
  assert.equal(migrate.calls[0].proc.killedWith, 'SIGTERM');
  assert.equal(django.state.secret, null, 'buildSpecs has nothing to start a server with');
  assert.equal(django.state.failure, null, 'a stop is not a failure');
  // And the next start is an ordinary one.
  django.cancelStart(); // nothing in flight: a no-op
  await prepared(ctx);
});

// ── a project deleted over HTTP ──────────────────────────────────────────────
// The page deletes with a DELETE of its own and then tells the app; the runner is the app's
// child and nothing else would stop it.

test('a deleted project\'s runner is stopped and forgotten; every other child is left alone', async () => {
  const { ctx, server, supervisor, listed, procs } = await running([3, 4]);
  try {
    supervisor.addRunner('box:1', { command: 'python', args: ['box'], env: {}, cwd: '/' });
    const snapshots = [];
    supervisor.on('status', (snap) => snapshots.push(snap));
    listed.rows = listed.rows.filter((row) => row.id !== 3);
    assert.deepEqual(await django.ipc.projectDeleted(ctx, { projectId: '3' }), { ok: true });
    assert.equal(procs[1].killedWith, 'SIGTERM');
    assert.deepEqual(Object.keys(supervisor.snapshot().runners), ['4', 'box:1']);
    assert.deepEqual(Object.keys(snapshots[snapshots.length - 1].runners), ['4', 'box:1'], 'the runner panel is told');
    assert.equal(procs[2].killedWith, undefined, 'another project\'s runner');
    assert.equal(procs[3].killedWith, undefined, 'the box agent outlives the project');
    assert.equal(supervisor.server.status, 'up');
    // Told twice (a retry, a second window): nothing left to stop, and no error.
    assert.deepEqual(await django.ipc.projectDeleted(ctx, { projectId: 3 }), { ok: true });
  } finally { await supervisor.stop(); await server.close(); }
});

test('the page is not taken at its word: a project the server still lists keeps its runner', async () => {
  const { ctx, server, supervisor, listed, runnerProc } = await running();
  try {
    const kept = await django.ipc.projectDeleted(ctx, { projectId: 3 });
    assert.equal(kept.ok, false);
    assert.match(kept.error, /still exists/);
    listed.status = 500;
    const unknown = await django.ipc.projectDeleted(ctx, { projectId: 3 });
    assert.equal(unknown.ok, false);
    assert.match(unknown.error, /Could not confirm the project is gone.*HTTP 500/);
    assert.equal(runnerProc.killedWith, undefined);
    assert.equal(supervisor.snapshot().runners[3].status, 'up');
    for (const projectId of [0, -1, 'x', '../3', null, 1.5]) {
      assert.deepEqual(await django.ipc.projectDeleted(ctx, { projectId }), { ok: false, error: 'Invalid projectId.' });
    }
    assert.deepEqual(await django.ipc.projectDeleted(ctx), { ok: false, error: 'Invalid projectId.' });
    assert.equal(server.seen.filter((r) => r.url.includes('local-projects')).length, 3, 'a bad id asks the server nothing');
    ctx.supervisor = null;
    assert.deepEqual(await django.ipc.projectDeleted(ctx, { projectId: 3 }), { ok: false, error: 'Services not running.' });
  } finally { await supervisor.stop(); await server.close(); }
});

test('a stop while the server is still answering: the old supervisor is not reached into', async () => {
  const { ctx, server, supervisor, listed, runnerProc } = await running();
  try {
    listed.rows = [];
    const answer = django.ipc.projectDeleted(ctx, { projectId: 3 });
    ctx.supervisor = realSupervisor().supervisor; // main.js replaced it: a restart
    assert.deepEqual(await answer, { ok: true });
    assert.equal(runnerProc.killedWith, undefined, 'that supervisor is stopped by whoever replaced it');
    await ctx.supervisor.stop();
  } finally { await supervisor.stop(); await server.close(); }
});

// ── what a deleted project's runner left in the user's repository ────────────
// A ticket killed mid-run leaves /tmp/varic-worktree* registered there; the runner's own
// cleaner (`python -m runner.clear_worktrees`) is run in that folder once the runner is gone.

function fakeCleaner({ exit = 0, hang = false, throws = false } = {}) {
  const calls = [];
  const spawnFn = (command, args, opts) => {
    if (throws) throw new Error('spawn EACCES');
    const proc = new EventEmitter();
    proc.stderr = new EventEmitter();
    proc.kill = (sig) => { proc.killedWith = sig; setImmediate(() => proc.emit('close', null, sig)); return true; };
    calls.push({ command, args, opts, proc });
    if (!hang) setImmediate(() => { proc.stderr.emit('data', 'fatal: not a git repository\n'); proc.emit('close', exit, null); });
    return proc;
  };
  return { calls, spawnFn };
}

test('a deleted project\'s worktrees are cleared by the runner\'s own cleaner, in its folder, once its runner is gone', async () => {
  const { ctx, server, supervisor, listed, procs, runnerProc } = await running([3, 4]);
  const before = { ...process.env };
  Object.assign(process.env, { VARIC_TAG: '-t1', ANTHROPIC_API_KEY: 'sk-canary', SOME_CANARY: 'canary' });
  try {
    const repo = listed.rows[0].repo_path;
    listed.rows = listed.rows.filter((row) => row.id !== 3);
    const cleaner = fakeCleaner();
    let runnerGoneFirst = null;
    const spawnFn = (...a) => { runnerGoneFirst = runnerProc.killedWith === 'SIGTERM' && !supervisor.runners.has(3); return cleaner.spawnFn(...a); };
    assert.deepEqual(await django.ipc.projectDeleted(ctx, { projectId: 3 }, { spawnFn }), { ok: true });
    assert.equal(cleaner.calls.length, 1);
    const { command, args, opts } = cleaner.calls[0];
    assert.equal(command, '/venv/bin/python');
    assert.deepEqual(args, ['-m', 'runner.clear_worktrees']);
    assert.equal(opts.cwd, repo);
    assert.equal(runnerGoneFirst, true, 'the runner holds its run lock until it is gone');
    assert.deepEqual(Object.keys(opts.env).sort(), ['HOME', 'LANG', 'PATH', 'TMPDIR', 'VARIC_TAG'].filter((k) => process.env[k]).concat('PYTHONPATH', 'PYTHONPYCACHEPREFIX').sort());
    assert.equal(opts.env.VARIC_TAG, '-t1', 'the names it looks for are the runner\'s');
    assert.equal(opts.env.PYTHONPATH, path.resolve(__dirname, '..', '..', '..', 'services'));
    assert.ok(!JSON.stringify(opts.env).includes('canary'));
    assert.equal(procs[2].killedWith, undefined, 'another project\'s runner');
    // Told again: the folder was forgotten with the project, so nothing is run twice.
    assert.deepEqual(await django.ipc.projectDeleted(ctx, { projectId: 3 }, { spawnFn }), { ok: true });
    assert.equal(cleaner.calls.length, 1);
  } finally {
    for (const key of Object.keys(process.env)) if (!(key in before)) delete process.env[key];
    await supervisor.stop(); await server.close();
  }
});

test('a project that still exists has nothing cleared', async () => {
  const { ctx, server, supervisor } = await running();
  try {
    const cleaner = fakeCleaner();
    assert.equal((await django.ipc.projectDeleted(ctx, { projectId: 3 }, { spawnFn: cleaner.spawnFn })).ok, false);
    assert.equal(cleaner.calls.length, 0);
  } finally { await supervisor.stop(); await server.close(); }
});

test('a cleaner that fails, cannot start or never ends does not fail the delete', async () => {
  for (const [how, opts] of [['fails', { exit: 1 }], ['throws', { throws: true }], ['hangs', { hang: true }]]) {
    const { ctx, server, supervisor, listed } = await running();
    try {
      listed.rows = [];
      const cleaner = fakeCleaner(opts);
      const logged = [];
      ctx.log = (entry) => logged.push(entry.line);
      const t0 = Date.now();
      assert.deepEqual(await django.ipc.projectDeleted(ctx, { projectId: 3 }, { spawnFn: cleaner.spawnFn, timeoutMs: 50 }), { ok: true }, how);
      assert.ok(Date.now() - t0 < 5000, how);
      assert.ok(logged.some((line) => /project 3: .*worktrees.*not cleared/.test(line)), `${how}: ${logged.join('|')}`);
      if (how === 'hangs') assert.equal(cleaner.calls[0].proc.killedWith, 'SIGKILL');
      if (how === 'fails') assert.ok(logged.some((line) => line.includes('not a git repository')), 'git\'s own words are in the log');
    } finally { await supervisor.stop(); await server.close(); }
  }
});

test('a project whose folder is gone has no cleaner run in it', async () => {
  const { ctx, server, supervisor, listed } = await running();
  try {
    fs.rmSync(listed.rows[0].repo_path, { recursive: true });
    listed.rows = [];
    const cleaner = fakeCleaner();
    assert.deepEqual(await django.ipc.projectDeleted(ctx, { projectId: 3 }, { spawnFn: cleaner.spawnFn }), { ok: true });
    assert.equal(cleaner.calls.length, 0);
  } finally { await supervisor.stop(); await server.close(); }
});

test('the UI opens at the page it is given, and at its home without one', async () => {
  const { ctx, server } = await started({ 'GET /': () => [200, UI], 'POST /api/devtools/auth/local-session/': signInOk });
  try {
    for (const [path, want] of [['/workspaces/new?kind=team&name=Acme', '/workspaces/new?kind=team&name=Acme'], [null, '/']]) {
      await django.loadUi(ctx, { path });
      assert.equal(ctx.win.loads.at(-1), `${server.baseUrl}${want}`);
    }
  } finally { await server.close(); }
});
