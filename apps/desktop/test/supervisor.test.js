const { test } = require('node:test');
const assert = require('node:assert');
const { EventEmitter } = require('events');
const { Child, Supervisor, killTreeWindows } = require('../lib/supervisor');

// Fake child process: an EventEmitter with stdout/stderr emitters and a kill()
// that records signals and (optionally) emits exit.
function fakeProc() {
  const p = new EventEmitter();
  p.stdout = new EventEmitter();
  p.stderr = new EventEmitter();
  p.killed = [];
  p.kill = (sig) => {
    p.killed.push(sig);
    return true;
  };
  return p;
}

function spawnFactory(procs) {
  // returns a spawnFn that hands out queued fake procs in order
  let i = 0;
  return () => procs[i++];
}

test('Child.start marks up and captures logs', () => {
  const proc = fakeProc();
  const c = new Child('backend', { command: 'py', args: [], env: {}, cwd: '/s' }, spawnFactory([proc]));
  const lines = [];
  c.on('log', (l) => lines.push(l));
  c.start();
  assert.equal(c.status, 'up');
  assert.ok(c.isUp());
  proc.stdout.emit('data', 'hello\nworld\n');
  // Entries are enriched: { stream, line, ts }.
  assert.equal(lines.length, 2);
  assert.equal(lines[0].line, 'hello');
  assert.equal(lines[0].stream, 'stdout');
  assert.equal(typeof lines[0].ts, 'number');
  assert.equal(lines[1].line, 'world');
});

test('Child.start is idempotent', () => {
  const proc = fakeProc();
  let spawnCount = 0;
  const c = new Child('x', { command: 'py', args: [], env: {}, cwd: '/s' }, () => {
    spawnCount++;
    return proc;
  });
  c.start();
  c.start();
  assert.equal(spawnCount, 1);
});

test('Child exit flips status to exited and clears proc', () => {
  const proc = fakeProc();
  const c = new Child('x', { command: 'py', args: [], env: {}, cwd: '/s' }, spawnFactory([proc]));
  c.start();
  proc.emit('exit', 1, null);
  assert.equal(c.status, 'exited');
  assert.equal(c.exitCode, 1);
  assert.equal(c.proc, null);
});

test('Child.stop sends SIGTERM then resolves on exit', async () => {
  const proc = fakeProc();
  const c = new Child('x', { command: 'py', args: [], env: {}, cwd: '/s' }, spawnFactory([proc]));
  c.start();
  const stopP = c.stop();
  assert.deepEqual(proc.killed, ['SIGTERM']);
  proc.emit('exit', 0, 'SIGTERM');
  await stopP;
  assert.equal(c.status, 'down');
});

test('Child.stop escalates to SIGKILL after timeout', async () => {
  const proc = fakeProc();
  const c = new Child('x', { command: 'py', args: [], env: {}, cwd: '/s' }, spawnFactory([proc]));
  c.start();
  let fire;
  const stopP = c.stop({
    timeoutMs: 10,
    setTimer: (fn) => { fire = fn; return 1; },
    clearTimer: () => {},
  });
  assert.deepEqual(proc.killed, ['SIGTERM']);
  fire(); // simulate timeout elapsing
  assert.deepEqual(proc.killed, ['SIGTERM', 'SIGKILL']);
  proc.emit('exit', null, 'SIGKILL');
  await stopP;
  assert.equal(c.status, 'down');
});

test('Child.stop on a down child resolves immediately', async () => {
  const c = new Child('x', { command: 'py', args: [], env: {}, cwd: '/s' }, spawnFactory([fakeProc()]));
  await c.stop();
  assert.equal(c.status, 'down');
});

// Windows: a kill there ends ONE process with no handler run, so what that process started
// (a runner's model CLI) outlives the app. The tree is ended by name instead.
test('Child.stop on Windows ends the whole tree and sends no signal', async () => {
  const proc = fakeProc();
  const c = new Child('x', { command: 'py', args: [], env: {}, cwd: '/s' }, spawnFactory([proc]));
  c.start();
  const trees = [];
  const stopP = c.stop({ platform: 'win32', killTree: (p) => trees.push(p) });
  assert.deepEqual(trees, [proc]);
  assert.deepEqual(proc.killed, []);
  proc.emit('exit', 1, null);
  await stopP;
  assert.equal(c.status, 'down');
});

test('Child.stop on Windows still ends the process itself when the tree kill did nothing', async () => {
  const proc = fakeProc();
  const c = new Child('x', { command: 'py', args: [], env: {}, cwd: '/s' }, spawnFactory([proc]));
  c.start();
  let fire;
  const stopP = c.stop({ platform: 'win32', killTree: () => {}, setTimer: (fn) => { fire = fn; return 1; }, clearTimer: () => {} });
  fire();
  assert.deepEqual(proc.killed, ['SIGKILL']);
  proc.emit('exit', null, 'SIGKILL');
  await stopP;
});

test('killTreeWindows asks taskkill for the tree, and ends the root itself if taskkill cannot start', () => {
  const proc = fakeProc();
  proc.pid = 4321;
  const calls = [];
  const taskkill = new EventEmitter();
  killTreeWindows(proc, (command, args) => { calls.push([command, args]); return taskkill; });
  assert.deepEqual(calls, [['taskkill', ['/PID', '4321', '/T', '/F']]]);
  assert.deepEqual(proc.killed, []);
  taskkill.emit('error', new Error('spawn taskkill ENOENT'));
  assert.equal(proc.killed.length, 1);
});

test('Supervisor.stop on Windows ends every tree, runners before the server', async () => {
  const orch = fakeProc();
  const r1 = fakeProc();
  const sup = new Supervisor({
    serverSpec: { command: 'py', args: [], env: {}, cwd: '/s' },
    runnerSpecs: runnerSpecs([1]),
    spawnFn: spawnFactory([orch, r1]),
  });
  sup.start();
  const order = [];
  await sup.stop({ platform: 'win32', killTree: (p) => { order.push(p === orch ? 'orch' : 'r1'); p.emit('exit', 1, null); } });
  assert.deepEqual(order, ['r1', 'orch']);
  assert.deepEqual([...orch.killed, ...r1.killed], []);
});

// Build runnerSpecs from a list of projectIds (specs are placeholders; the fake
// spawn ignores them).
function runnerSpecs(ids) {
  return ids.map((projectId) => ({ projectId, spec: { command: 'py', args: [], env: {}, cwd: '/s' } }));
}

test('Supervisor starts the server then one runner per project', () => {
  const orch = fakeProc();
  const r1 = fakeProc();
  const r2 = fakeProc();
  const sup = new Supervisor({
    serverSpec: { command: 'py', args: [], env: {}, cwd: '/s' },
    runnerSpecs: runnerSpecs([1, 2]),
    spawnFn: spawnFactory([orch, r1, r2]),
  });
  sup.start();
  assert.equal(sup.server.isUp(), true);
  assert.equal(sup.runners.get(1).isUp(), true);
  assert.equal(sup.runners.get(2).isUp(), true);
  assert.equal(sup.runners.size, 2);
});

test('Supervisor stops ALL runners (reverse order) before the server', async () => {
  const orch = fakeProc();
  const r1 = fakeProc();
  const r2 = fakeProc();
  const order = [];
  orch.kill = (s) => { order.push('orch:' + s); orch.emit('exit', 0, s); };
  r1.kill = (s) => { order.push('r1:' + s); r1.emit('exit', 0, s); };
  r2.kill = (s) => { order.push('r2:' + s); r2.emit('exit', 0, s); };
  const sup = new Supervisor({
    serverSpec: { command: 'py', args: [], env: {}, cwd: '/s' },
    runnerSpecs: runnerSpecs([1, 2]),
    spawnFn: spawnFactory([orch, r1, r2]),
  });
  sup.start();
  await sup.stop();
  // Reverse insertion order: r2 then r1, the server last.
  assert.deepEqual(order, ['r2:SIGTERM', 'r1:SIGTERM', 'orch:SIGTERM']);
});

test('Supervisor.addRunner spawns a new project runner live, idempotent', () => {
  const orch = fakeProc();
  const r1 = fakeProc();
  const rNew = fakeProc();
  const sup = new Supervisor({
    serverSpec: { command: 'py', args: [], env: {}, cwd: '/s' },
    runnerSpecs: runnerSpecs([1]),
    spawnFn: spawnFactory([orch, r1, rNew]),
  });
  sup.start();
  assert.equal(sup.runners.size, 1);
  const child = sup.addRunner(7, { command: 'py', args: [], env: {}, cwd: '/s' });
  assert.equal(sup.runners.size, 2);
  assert.equal(child.isUp(), true);
  assert.equal(child.name, 'runner:7');
  // idempotent: re-adding the same id returns the existing child, no new spawn
  const again = sup.addRunner(7, { command: 'py', args: [], env: {}, cwd: '/s' });
  assert.equal(again, child);
  assert.equal(sup.runners.size, 2);
});

test('Supervisor.removeRunner stops and drops the runner', async () => {
  const orch = fakeProc();
  const r1 = fakeProc();
  const r2 = fakeProc();
  r2.kill = (s) => r2.emit('exit', 0, s);
  const sup = new Supervisor({
    serverSpec: { command: 'py', args: [], env: {}, cwd: '/s' },
    runnerSpecs: runnerSpecs([1, 2]),
    spawnFn: spawnFactory([orch, r1, r2]),
  });
  sup.start();
  await sup.removeRunner(2);
  assert.equal(sup.runners.has(2), false);
  assert.equal(sup.runners.size, 1);
});

test('Supervisor snapshot + per-project log tagging', () => {
  const orch = fakeProc();
  const r1 = fakeProc();
  const r2 = fakeProc();
  const sup = new Supervisor({
    serverSpec: { command: 'py', args: [], env: {}, cwd: '/s' },
    runnerSpecs: runnerSpecs([1, 2]),
    spawnFn: spawnFactory([orch, r1, r2]),
  });
  const events = [];
  sup.on('log', (e) => events.push(e));
  sup.start();
  orch.stdout.emit('data', 'orchline\n');
  r1.stderr.emit('data', 'run1line\n');
  r2.stdout.emit('data', 'run2line\n');
  // Supervisor-level entries carry source + stream + ts.
  assert.equal(events[0].source, 'backend');
  assert.equal(events[0].line, 'orchline');
  assert.equal(events[0].stream, 'stdout');
  assert.equal(typeof events[0].ts, 'number');
  assert.equal(events[1].source, 'runner:1');
  assert.equal(events[1].line, 'run1line');
  assert.equal(events[1].stream, 'stderr'); // stderr pipe tags the stream
  assert.equal(events[2].source, 'runner:2');
  assert.equal(events[2].line, 'run2line');
  const snap = sup.snapshot();
  assert.equal(snap.orchestrator.status, 'up');
  assert.equal(snap.runners[1].status, 'up');
  assert.equal(snap.runners[2].status, 'up');
  const recent = sup.recentLogs();
  assert.equal(recent.length, 3);
  // recentLogs returns enriched objects across the server + runners.
  assert.equal(recent[0].source, 'backend');
  assert.equal(recent[0].stream, 'stdout');
  assert.equal(recent[0].line, 'orchline');
  assert.equal(typeof recent[0].ts, 'number');
  assert.equal(recent[1].stream, 'stderr'); // runner:1 was a stderr line
});

// ── Per-project lifecycle (in-app Runner panel) ────────────────────────────────

test('Supervisor.stopRunner stops ONE project, KEEPS it in the map, leaves siblings up', async () => {
  const orch = fakeProc();
  const r1 = fakeProc();
  const r2 = fakeProc();
  r2.kill = (s) => r2.emit('exit', 0, s);
  const sup = new Supervisor({
    serverSpec: { command: 'py', args: [], env: {}, cwd: '/s' },
    runnerSpecs: runnerSpecs([1, 2]),
    spawnFn: spawnFactory([orch, r1, r2]),
  });
  sup.start();
  const ok = await sup.stopRunner(2);
  assert.equal(ok, true);
  assert.equal(sup.runners.has(2), true);            // kept (unlike removeRunner)
  assert.equal(sup.runners.get(2).status, 'down');
  assert.equal(sup.runners.get(1).isUp(), true);     // sibling untouched
  assert.equal(sup.server.isUp(), true);       // server untouched
});

test('Supervisor.stopRunner emits a status snapshot showing the runner down', async () => {
  const orch = fakeProc();
  const r1 = fakeProc();
  r1.kill = (s) => r1.emit('exit', 0, s);
  const sup = new Supervisor({
    serverSpec: { command: 'py', args: [], env: {}, cwd: '/s' },
    runnerSpecs: runnerSpecs([1]),
    spawnFn: spawnFactory([orch, r1]),
  });
  sup.start();
  const snaps = [];
  sup.on('status', (snap) => snaps.push(snap));
  await sup.stopRunner(1);
  assert.ok(snaps.length > 0);
  assert.equal(snaps[snaps.length - 1].runners[1].status, 'down');
});

test('Supervisor.startRunner re-spawns a stopped project runner', async () => {
  const orch = fakeProc();
  const r1 = fakeProc();
  const r1b = fakeProc();
  r1.kill = (s) => r1.emit('exit', 0, s);
  const sup = new Supervisor({
    serverSpec: { command: 'py', args: [], env: {}, cwd: '/s' },
    runnerSpecs: runnerSpecs([1]),
    spawnFn: spawnFactory([orch, r1, r1b]),
  });
  sup.start();
  await sup.stopRunner(1);
  assert.equal(sup.runners.get(1).status, 'down');
  const ok = sup.startRunner(1);
  assert.equal(ok, true);
  assert.equal(sup.runners.get(1).isUp(), true);
  assert.equal(sup.runners.get(1).proc, r1b);        // re-spawned from the stored spec
});

test('Supervisor.restartRunner stops then re-spawns the same project, siblings untouched', async () => {
  const orch = fakeProc();
  const r1 = fakeProc();
  const r2 = fakeProc();
  const r2b = fakeProc();
  r2.kill = (s) => r2.emit('exit', 0, s);
  const sup = new Supervisor({
    serverSpec: { command: 'py', args: [], env: {}, cwd: '/s' },
    runnerSpecs: runnerSpecs([1, 2]),
    spawnFn: spawnFactory([orch, r1, r2, r2b]),
  });
  sup.start();
  const ok = await sup.restartRunner(2);
  assert.equal(ok, true);
  assert.equal(sup.runners.get(2).isUp(), true);
  assert.equal(sup.runners.get(2).proc, r2b);        // fresh child
  assert.equal(sup.runners.get(1).proc, r1);         // sibling never bounced
  assert.equal(sup.server.isUp(), true);
});

test('Supervisor snapshot carries exitSignal for a signal-killed runner (crash vs stop)', () => {
  const orch = fakeProc();
  const r1 = fakeProc();
  const sup = new Supervisor({
    serverSpec: { command: 'py', args: [], env: {}, cwd: '/s' },
    runnerSpecs: runnerSpecs([1]),
    spawnFn: spawnFactory([orch, r1]),
  });
  sup.start();
  r1.emit('exit', null, 'SIGSEGV'); // killed by signal, no exit code
  const snap = sup.snapshot();
  assert.equal(snap.runners[1].status, 'exited');
  assert.equal(snap.runners[1].exitCode, null);
  assert.equal(snap.runners[1].exitSignal, 'SIGSEGV');
});

test('Supervisor per-project controls no-op (false) for an unknown project id', async () => {
  const orch = fakeProc();
  const r1 = fakeProc();
  const sup = new Supervisor({
    serverSpec: { command: 'py', args: [], env: {}, cwd: '/s' },
    runnerSpecs: runnerSpecs([1]),
    spawnFn: spawnFactory([orch, r1]),
  });
  sup.start();
  assert.equal(sup.startRunner(999), false);
  assert.equal(await sup.stopRunner(999), false);
  assert.equal(await sup.restartRunner(999), false);
});

// ── bridge children (extension bridge v1) ────────────────────────────────────
// A bridge runner registers under the STRING key 'bridge:<projectId>' so it
// coexists with the same project's local runner (numeric key). Snapshot, logs
// and reverse teardown treat it as just another runner child.
test("Supervisor: 'bridge:1' coexists with runner 1; snapshot exposes both", () => {
  const orch = fakeProc();
  const r1 = fakeProc();
  const b1 = fakeProc();
  const sup = new Supervisor({
    serverSpec: { command: 'py', args: [], env: {}, cwd: '/s' },
    runnerSpecs: runnerSpecs([1]),
    spawnFn: spawnFactory([orch, r1, b1]),
  });
  sup.start();
  const child = sup.addRunner('bridge:1', { command: 'py', args: [], env: {}, cwd: '/s' });
  assert.equal(child.name, 'bridge:1');
  assert.equal(sup.runners.size, 2);
  assert.equal(sup.runners.get(1).isUp(), true);
  assert.equal(sup.runners.get('bridge:1').isUp(), true);
  const snap = sup.snapshot();
  assert.ok('1' in snap.runners);
  assert.ok('bridge:1' in snap.runners);
  assert.equal(snap.runners['bridge:1'].status, 'up');
});

test('Supervisor reverse teardown includes the bridge child (last in, first out)', async () => {
  const orch = fakeProc();
  const r1 = fakeProc();
  const b1 = fakeProc();
  const order = [];
  orch.kill = (s) => { order.push('orch'); orch.emit('exit', 0, s); };
  r1.kill = (s) => { order.push('r1'); r1.emit('exit', 0, s); };
  b1.kill = (s) => { order.push('b1'); b1.emit('exit', 0, s); };
  const sup = new Supervisor({
    serverSpec: { command: 'py', args: [], env: {}, cwd: '/s' },
    runnerSpecs: runnerSpecs([1]),
    spawnFn: spawnFactory([orch, r1, b1]),
  });
  sup.start();
  sup.addRunner('bridge:1', { command: 'py', args: [], env: {}, cwd: '/s' });
  await sup.stop();
  assert.deepEqual(order, ['b1', 'r1', 'orch']);
});

test('Supervisor.removeRunner drops a bridge child by its string key', async () => {
  const orch = fakeProc();
  const b1 = fakeProc();
  b1.kill = (s) => b1.emit('exit', 0, s);
  const sup = new Supervisor({
    serverSpec: { command: 'py', args: [], env: {}, cwd: '/s' },
    runnerSpecs: [],
    spawnFn: spawnFactory([orch, b1]),
  });
  sup.start();
  sup.addRunner('bridge:1', { command: 'py', args: [], env: {}, cwd: '/s' });
  await sup.removeRunner('bridge:1');
  assert.equal(sup.runners.has('bridge:1'), false);
  assert.equal(sup.runners.size, 0);
});

test('Supervisor.removeRunner: a losing concurrent removal never evicts another runner', async () => {
  // child.stop() awaits a real SIGTERM->exit, so two overlapping removals of the SAME
  // key both pass the `!child` guard. The loser then finds indexOf === -1, and an
  // unguarded splice(-1, 1) would drop the LAST _order entry — another project's live
  // runner, which keeps running while vanishing from snapshot() and stop().
  const orch = fakeProc();
  const b1 = fakeProc();
  const r7 = fakeProc();
  // b1 exits only when released, so both removals are in flight together
  let release;
  const exited = new Promise((res) => { release = res; });
  b1.kill = (s) => { exited.then(() => b1.emit('exit', 0, s)); };
  r7.kill = (s) => r7.emit('exit', 0, s);
  const sup = new Supervisor({
    serverSpec: { command: 'py', args: [], env: {}, cwd: '/s' },
    runnerSpecs: [],
    spawnFn: spawnFactory([orch, b1, r7]),
  });
  sup.start();
  sup.addRunner('bridge:1', { command: 'py', args: [], env: {}, cwd: '/s' });
  sup.addRunner(7, { command: 'py', args: [], env: {}, cwd: '/s' }); // the innocent bystander

  const both = Promise.all([sup.removeRunner('bridge:1'), sup.removeRunner('bridge:1')]);
  release();
  await both;

  assert.equal(sup.runners.has('bridge:1'), false);
  assert.equal(sup.runners.has(7), true, 'runner 7 must survive both removals');
  assert.deepEqual(sup._order, [7], '_order must still carry the surviving runner');
  assert.ok('7' in sup.snapshot().runners, 'a surviving runner must stay visible to snapshot()');
});

test('Supervisor.removeRunner emits a status snapshot (stale tray rows after a delete)', async () => {
  const orch = fakeProc();
  const b1 = fakeProc();
  b1.kill = (s) => b1.emit('exit', 0, s);
  const sup = new Supervisor({
    serverSpec: { command: 'py', args: [], env: {}, cwd: '/s' },
    runnerSpecs: [],
    spawnFn: spawnFactory([orch, b1]),
  });
  sup.start();
  sup.addRunner('bridge:1', { command: 'py', args: [], env: {}, cwd: '/s' });
  const snaps = [];
  sup.on('status', (s) => snaps.push(s));
  await sup.removeRunner('bridge:1');
  // the LAST snapshot pushed must no longer carry the removed child
  assert.ok(snaps.length > 0);
  assert.equal('bridge:1' in snaps[snaps.length - 1].runners, false);
});
