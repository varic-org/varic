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
// (an agent's model CLI) outlives the app. The tree is ended by name instead.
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

const SPEC = { command: 'py', args: [], env: {}, cwd: '/s' };

// A started Supervisor with one child per key; `procs` are handed out server first.
function started(procs, keys) {
  const sup = new Supervisor({ serverSpec: SPEC, spawnFn: spawnFactory(procs) });
  sup.start();
  for (const key of keys) sup.addChild(key, SPEC);
  return sup;
}

test('Supervisor.stop on Windows ends every tree, children before the server', async () => {
  const orch = fakeProc();
  const b1 = fakeProc();
  const sup = started([orch, b1], ['box:1']);
  const order = [];
  await sup.stop({ platform: 'win32', killTree: (p) => { order.push(p === orch ? 'orch' : 'b1'); p.emit('exit', 1, null); } });
  assert.deepEqual(order, ['b1', 'orch']);
  assert.deepEqual([...orch.killed, ...b1.killed], []);
});

test('Supervisor starts the server alone, and a restart brings its children back', async () => {
  const orch = fakeProc();
  const b1 = fakeProc();
  const orch2 = fakeProc();
  const b1b = fakeProc();
  orch.kill = (s) => orch.emit('exit', 0, s);
  b1.kill = (s) => b1.emit('exit', 0, s);
  const sup = new Supervisor({ serverSpec: SPEC, spawnFn: spawnFactory([orch, b1, orch2, b1b]) });
  sup.start();
  assert.equal(sup.server.isUp(), true);
  assert.equal(sup.children.size, 0);
  sup.addChild('box:1', SPEC);
  await sup.restart();
  assert.equal(sup.server.proc, orch2);
  assert.equal(sup.children.get('box:1').proc, b1b);
});

test('Supervisor stops ALL children (reverse order) before the server', async () => {
  const orch = fakeProc();
  const b1 = fakeProc();
  const b2 = fakeProc();
  const order = [];
  orch.kill = (s) => { order.push('orch:' + s); orch.emit('exit', 0, s); };
  b1.kill = (s) => { order.push('b1:' + s); b1.emit('exit', 0, s); };
  b2.kill = (s) => { order.push('b2:' + s); b2.emit('exit', 0, s); };
  const sup = started([orch, b1, b2], ['box:1', 'box:2']);
  await sup.stop();
  assert.deepEqual(order, ['b2:SIGTERM', 'b1:SIGTERM', 'orch:SIGTERM']);
});

test('Supervisor.addChild spawns a child live, named by its key, idempotent', () => {
  const sup = started([fakeProc(), fakeProc(), fakeProc()], ['box:1']);
  assert.equal(sup.children.size, 1);
  const child = sup.addChild('box:7', SPEC);
  assert.equal(sup.children.size, 2);
  assert.equal(child.isUp(), true);
  assert.equal(child.name, 'box:7');
  // re-adding the same key returns the existing child, no new spawn
  assert.equal(sup.addChild('box:7', SPEC), child);
  assert.equal(sup.children.size, 2);
});

test('Supervisor.removeChild stops and drops the child', async () => {
  const b2 = fakeProc();
  b2.kill = (s) => b2.emit('exit', 0, s);
  const sup = started([fakeProc(), fakeProc(), b2], ['box:1', 'box:2']);
  await sup.removeChild('box:2');
  assert.equal(sup.children.has('box:2'), false);
  assert.equal(sup.children.size, 1);
});

test('Supervisor snapshot + per-child log tagging', () => {
  const orch = fakeProc();
  const b1 = fakeProc();
  const b2 = fakeProc();
  const sup = new Supervisor({ serverSpec: SPEC, spawnFn: spawnFactory([orch, b1, b2]) });
  const events = [];
  sup.on('log', (e) => events.push(e));
  sup.start();
  sup.addChild('box:1', SPEC);
  sup.addChild('box:2', SPEC);
  orch.stdout.emit('data', 'orchline\n');
  b1.stderr.emit('data', 'box1line\n');
  b2.stdout.emit('data', 'box2line\n');
  // Supervisor-level entries carry source + stream + ts.
  assert.equal(events[0].source, 'backend');
  assert.equal(events[0].line, 'orchline');
  assert.equal(events[0].stream, 'stdout');
  assert.equal(typeof events[0].ts, 'number');
  assert.equal(events[1].source, 'box:1');
  assert.equal(events[1].line, 'box1line');
  assert.equal(events[1].stream, 'stderr'); // stderr pipe tags the stream
  assert.equal(events[2].source, 'box:2');
  assert.equal(events[2].line, 'box2line');
  const snap = sup.snapshot();
  assert.equal(snap.orchestrator.status, 'up');
  assert.equal(snap.runners['box:1'].status, 'up');
  assert.equal(snap.runners['box:2'].status, 'up');
  const recent = sup.recentLogs();
  assert.equal(recent.length, 3);
  // recentLogs returns enriched objects across the server + children.
  assert.equal(recent[0].source, 'backend');
  assert.equal(recent[0].stream, 'stdout');
  assert.equal(recent[0].line, 'orchline');
  assert.equal(typeof recent[0].ts, 'number');
  assert.equal(recent[1].stream, 'stderr');
});

test('Supervisor.stopChild stops ONE child, KEEPS it in the map, leaves siblings up', async () => {
  const b2 = fakeProc();
  b2.kill = (s) => b2.emit('exit', 0, s);
  const sup = started([fakeProc(), fakeProc(), b2], ['box:1', 'box:2']);
  assert.equal(await sup.stopChild('box:2'), true);
  assert.equal(sup.children.has('box:2'), true);            // kept (unlike removeChild)
  assert.equal(sup.children.get('box:2').status, 'down');
  assert.equal(sup.children.get('box:1').isUp(), true);     // sibling untouched
  assert.equal(sup.server.isUp(), true);
  assert.equal(await sup.stopChild('box:999'), false);
});

test('Supervisor.stopChild emits a status snapshot showing the child down', async () => {
  const b1 = fakeProc();
  b1.kill = (s) => b1.emit('exit', 0, s);
  const sup = started([fakeProc(), b1], ['box:1']);
  const snaps = [];
  sup.on('status', (snap) => snaps.push(snap));
  await sup.stopChild('box:1');
  assert.ok(snaps.length > 0);
  assert.equal(snaps[snaps.length - 1].runners['box:1'].status, 'down');
});

test('Supervisor snapshot carries exitSignal for a signal-killed child (crash vs stop)', () => {
  const b1 = fakeProc();
  const sup = started([fakeProc(), b1], ['box:1']);
  b1.emit('exit', null, 'SIGSEGV'); // killed by signal, no exit code
  const snap = sup.snapshot();
  assert.equal(snap.runners['box:1'].status, 'exited');
  assert.equal(snap.runners['box:1'].exitCode, null);
  assert.equal(snap.runners['box:1'].exitSignal, 'SIGSEGV');
});

test('Supervisor.removeChild: a losing concurrent removal never evicts another child', async () => {
  // child.stop() awaits a real SIGTERM->exit, so two overlapping removals of the SAME
  // key both pass the `!child` guard. The loser then finds indexOf === -1, and an
  // unguarded splice(-1, 1) would drop the LAST _order entry — another live child,
  // which keeps running while vanishing from snapshot() and stop().
  const b1 = fakeProc();
  const b7 = fakeProc();
  // b1 exits only when released, so both removals are in flight together
  let release;
  const exited = new Promise((res) => { release = res; });
  b1.kill = (s) => { exited.then(() => b1.emit('exit', 0, s)); };
  b7.kill = (s) => b7.emit('exit', 0, s);
  const sup = started([fakeProc(), b1, b7], ['box:1', 'box:7']); // box:7 is the innocent bystander

  const both = Promise.all([sup.removeChild('box:1'), sup.removeChild('box:1')]);
  release();
  await both;

  assert.equal(sup.children.has('box:1'), false);
  assert.equal(sup.children.has('box:7'), true, 'box:7 must survive both removals');
  assert.deepEqual(sup._order, ['box:7'], '_order must still carry the surviving child');
  assert.ok('box:7' in sup.snapshot().runners, 'a surviving child must stay visible to snapshot()');
});

test('Supervisor.removeChild emits a status snapshot (stale rows after a removal)', async () => {
  const b1 = fakeProc();
  b1.kill = (s) => b1.emit('exit', 0, s);
  const sup = started([fakeProc(), b1], ['box:1']);
  const snaps = [];
  sup.on('status', (s) => snaps.push(s));
  await sup.removeChild('box:1');
  // the LAST snapshot pushed must no longer carry the removed child
  assert.ok(snaps.length > 0);
  assert.equal('box:1' in snaps[snaps.length - 1].runners, false);
});
