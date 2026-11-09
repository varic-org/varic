// runner-control: the in-app Runner panel's start/stop/restart for ONE project's
// runner child. The error strings are user-visible — they are asserted verbatim.
//
// The body does NOT write `lastSnapshot` or touch the tray: it RETURNS the snapshot
// and main.js does the write (docs/CONTRIBUTING.md §3b — a late-bound view fixes
// READS, not WRITES). That is asserted here too, because a sibling that quietly
// started writing would leave main.js's copy stale.
//
// Run: npm test --prefix apps/desktop

const test = require('node:test');
const assert = require('node:assert/strict');

const { runnerControl } = require('../lib/ipc-runner');

const SNAP = { orchestrator: { status: 'running' }, runners: { 7: { status: 'running' } } };

function fakeSupervisor(over = {}) {
  const calls = [];
  return {
    calls,
    runners: new Map([[7, {}]]),
    snapshot: () => SNAP,
    startRunner: (id) => calls.push(['start', id]),
    stopRunner: async (id) => calls.push(['stop', id]),
    restartRunner: async (id) => calls.push(['restart', id]),
    ...over,
  };
}

const ctxWith = (supervisor) => ({ supervisor });

test('a non-integer projectId is refused before anything is touched', async () => {
  const sup = fakeSupervisor();
  for (const projectId of [undefined, null, 'abc', 0, -1, 1.5, {}]) {
    const res = await runnerControl(ctxWith(sup), { projectId, action: 'start' });
    assert.deepEqual(res, { ok: false, error: 'Invalid projectId.' });
  }
  assert.deepEqual(sup.calls, []);
});

test('a numeric STRING projectId is accepted (the renderer sends strings)', async () => {
  const sup = fakeSupervisor();
  const res = await runnerControl(ctxWith(sup), { projectId: '7', action: 'start' });
  assert.deepEqual(res, { ok: true, snapshot: SNAP });
  assert.deepEqual(sup.calls, [['start', 7]]);
});

test('no supervisor / no runner for the project', async () => {
  assert.deepEqual(
    await runnerControl(ctxWith(null), { projectId: 7, action: 'start' }),
    { ok: false, error: 'Services not running.' },
  );
  const sup = fakeSupervisor({ runners: new Map() });
  assert.deepEqual(
    await runnerControl(ctxWith(sup), { projectId: 7, action: 'start' }),
    { ok: false, error: 'No runner for this project.' },
  );
});

test('each action reaches its supervisor method and returns the fresh snapshot', async () => {
  for (const action of ['start', 'stop', 'restart']) {
    const sup = fakeSupervisor();
    const res = await runnerControl(ctxWith(sup), { projectId: 7, action });
    assert.deepEqual(res, { ok: true, snapshot: SNAP });
    assert.deepEqual(sup.calls, [[action, 7]]);
  }
});

test('an unknown action is named back to the user', async () => {
  const sup = fakeSupervisor();
  const res = await runnerControl(ctxWith(sup), { projectId: 7, action: 'nuke' });
  assert.deepEqual(res, { ok: false, error: 'Unknown action: nuke' });
  assert.deepEqual(sup.calls, []);
});

test('a throwing supervisor never crosses the IPC boundary', async () => {
  const boom = fakeSupervisor({ startRunner: () => { throw new Error('spawn EACCES'); } });
  assert.deepEqual(
    await runnerControl(ctxWith(boom), { projectId: 7, action: 'start' }),
    { ok: false, error: 'spawn EACCES' },
  );
  const bare = fakeSupervisor({ stopRunner: async () => { throw 'nope'; } });
  assert.deepEqual(
    await runnerControl(ctxWith(bare), { projectId: 7, action: 'stop' }),
    { ok: false, error: 'nope' },
  );
});

test('the body neither refreshes the tray nor sends status — main.js owns that', async () => {
  const sup = fakeSupervisor();
  const ctx = {
    supervisor: sup,
    refreshTray: () => assert.fail('the sibling must not refresh the tray'),
    send: () => assert.fail('the sibling must not send status'),
  };
  await runnerControl(ctx, { projectId: 7, action: 'restart' });
});

test('the module is Electron-free', () => {
  const src = require('fs').readFileSync(require.resolve('../lib/ipc-runner'), 'utf8');
  assert.equal(src.includes("require('electron')"), false);
});
