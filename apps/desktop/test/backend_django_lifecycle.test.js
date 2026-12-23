// The backend: the local server going away after it started, and a stop that
// arrives before there is a server. The REAL Supervisor over children that are only event
// emitters; the rest is test/backend_django_kit.js.
const { test } = require('node:test');
const assert = require('node:assert');
const { EventEmitter } = require('events');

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

// A started app with one box agent ('box:9') beside the server.
async function running() {
  const { ctx, server } = await started({
    'GET /': () => [200, UI],
    'POST /api/devtools/host/local-box/': () => [200, [{ box_id: 9, token: 'vbh_BOX' }]],
  });
  const { supervisor, procs } = realSupervisor();
  ctx.supervisor = supervisor;
  assert.deepEqual(await django.afterStart(ctx), { ok: true });
  assert.equal(supervisor.snapshot().runners['box:9'].status, 'up');
  return { ctx, server, supervisor, procs, serverProc: procs[0], boxProc: procs[1] };
}
const ticks = () => new Promise((r) => setTimeout(r, 20));

test('the server dying after startup stops its box agents and says so, with a way to restart', async () => {
  const { ctx, server, supervisor, serverProc, boxProc } = await running();
  try {
    serverProc.emit('exit', null, 'SIGKILL');
    await ticks();
    assert.equal(boxProc.killedWith, 'SIGTERM', 'an agent must not go on polling a dead server');
    assert.equal(supervisor.snapshot().runners['box:9'].status, 'down');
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

test('the UI opens at the page it is given, and at its home without one', async () => {
  const { ctx, server } = await started({ 'GET /': () => [200, UI], 'POST /api/devtools/auth/local-session/': signInOk });
  try {
    for (const [path, want] of [['/workspaces/new?kind=team&name=Acme', '/workspaces/new?kind=team&name=Acme'], [null, '/']]) {
      await django.loadUi(ctx, { path });
      assert.equal(ctx.win.loads.at(-1), `${server.baseUrl}${want}`);
    }
  } finally { await server.close(); }
});
