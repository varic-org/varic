// A project runner exits 3 (services/runner/session_mode.py TOKEN_REFUSED) when the server
// refuses its token — the project's token was rotated. The app reads the project's row again
// and starts the runner once more on the new token, and only then. The REAL Supervisor runs
// over children that are only event emitters.
const { test } = require('node:test');
const assert = require('node:assert');
const { EventEmitter } = require('events');
const fs = require('fs');
const os = require('os');
const path = require('path');

const children = require('../lib/backend/children');
const { Supervisor } = require('../lib/supervisor');

const ticks = () => new Promise((r) => setTimeout(r, 20));

function setup(rows) {
  const procs = [];
  const spawnFn = (command, args, opts) => {
    const proc = new EventEmitter();
    Object.assign(proc, { args, env: opts.env });
    proc.kill = (sig) => { setImmediate(() => proc.emit('exit', null, sig)); return true; };
    procs.push(proc);
    return proc;
  };
  const supervisor = new Supervisor({ serverSpec: { command: 'python', args: ['server'], env: {}, cwd: '/' }, spawnFn });
  supervisor.start();
  const lines = [];
  const repo = fs.mkdtempSync(path.join(os.tmpdir(), 'varic-token-'));
  const ctx = {
    supervisor, dataDir: repo, appRoot: path.resolve(__dirname, '..'), packaged: false, runtime: { port: 8123 },
    log: (e) => lines.push(e.line),
  };
  let reads = 0;
  const reread = async () => { reads += 1; return rows(repo); };
  const runners = () => procs.filter((p) => p !== procs[0]);
  return { ctx, supervisor, lines, repo, reread, runners, reads: () => reads };
}

const tokenOf = (proc) => proc.args[proc.args.indexOf('--token') + 1];

test('exit 3 with a rotated token: the runner is started again on the new token', async () => {
  const s = setup((repo) => [{ id: 7, repo_path: repo, runner_token: 'vrt_NEW' }]);
  assert.ok(children.startRunner(s.ctx, { id: 7, repo_path: s.repo, runner_token: 'vrt_OLD' }, 'python', s.reread));
  assert.equal(tokenOf(s.runners()[0]), 'vrt_OLD');
  s.runners()[0].emit('exit', 3, null);
  await ticks();
  assert.equal(s.runners().length, 2);
  assert.equal(tokenOf(s.runners()[1]), 'vrt_NEW');
  assert.equal(s.supervisor.runners.get(7).status, 'up');
});

test('exit 3 with the same token: left stopped, said once, no loop', async () => {
  const s = setup((repo) => [{ id: 7, repo_path: repo, runner_token: 'vrt_OLD' }]);
  children.startRunner(s.ctx, { id: 7, repo_path: s.repo, runner_token: 'vrt_OLD' }, 'python', s.reread);
  s.runners()[0].emit('exit', 3, null);
  await ticks();
  assert.equal(s.runners().length, 1);
  assert.equal(s.reads(), 1);
  const said = s.lines.filter((l) => l.includes('project 7') && l.includes('refused'));
  assert.equal(said.length, 1);
  assert.ok(!said[0].includes('vrt_'), 'never the token');
});

test('any other exit code is not restarted, and the row is not read', async () => {
  const s = setup((repo) => [{ id: 7, repo_path: repo, runner_token: 'vrt_NEW' }]);
  children.startRunner(s.ctx, { id: 7, repo_path: s.repo, runner_token: 'vrt_OLD' }, 'python', s.reread);
  s.runners()[0].emit('exit', 1, null);
  await ticks();
  assert.equal(s.runners().length, 1);
  assert.equal(s.reads(), 0);
});

test('a stop we asked for is not restarted, even if the runner exits 3 on its way out', async () => {
  const s = setup((repo) => [{ id: 7, repo_path: repo, runner_token: 'vrt_NEW' }]);
  children.startRunner(s.ctx, { id: 7, repo_path: s.repo, runner_token: 'vrt_OLD' }, 'python', s.reread);
  const proc = s.runners()[0];
  proc.kill = () => { setImmediate(() => proc.emit('exit', 3, null)); return true; };
  await s.supervisor.stopRunner(7);
  await ticks();
  assert.equal(s.runners().length, 1);
  assert.equal(s.reads(), 0);

  const q = setup((repo) => [{ id: 8, repo_path: repo, runner_token: 'vrt_NEW' }]);
  children.startRunner(q.ctx, { id: 8, repo_path: q.repo, runner_token: 'vrt_OLD' }, 'python', q.reread);
  await q.supervisor.stop();
  await ticks();
  assert.equal(q.runners().length, 1);
  assert.equal(q.reads(), 0);
});
