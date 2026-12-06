// The local backend holds the team passes in its one worker's memory, and that worker can be
// replaced under a running app (lib/teampass.js): the shell never assumes the backend still
// holds what it took, and hands the passes it holds back -- without minting new ones.
//
// Run: npm test --prefix apps/desktop
const { test } = require('node:test');
const assert = require('node:assert/strict');

const { TOKEN, ACME, res, harness } = require('./teampass_kit');

const MINT = 'POST /api/devtools/workspaces/7/team-pass/';
const BOOT = '[2026-12-06 03:14:07 +0000] [4242] [INFO] Booting worker with pid: 4301';

test('the backend forgot the pass it took: the next refresh hands the held one back, minting nothing', async () => {
  const h = harness();
  await h.tp.refresh();
  // The push above was accepted; the worker that held it is gone and the new one holds no link.
  h.pushAnswer = () => res(200, { workspace: ACME, team: { online: true }, held: null });
  await h.tp.refresh();
  assert.equal(h.pushes.length, 2, 'pushed again, whatever the shell believes the backend holds');
  assert.equal(h.pushes[1].body.pass.token, TOKEN);
  assert.deepEqual(h.hosted, [MINT], 'the pass held is pushed, not minted again');
  assert.equal(h.switched, 2, 'the page reads again: its lists were answered with no team');
});

test('a backend that still held the workspace is pushed to quietly: the page is not told', async () => {
  const h = harness();
  await h.tp.refresh();
  h.pushAnswer = () => res(200, { workspace: ACME, team: { online: true }, held: ACME.id });
  await h.tp.refresh();
  await h.tp.refresh();
  assert.equal(h.pushes.length, 3);
  assert.deepEqual(h.hosted, [MINT]);
  assert.equal(h.switched, 1, 'only the first push changed what the backend shows');
});

test('the backend logs a worker boot: the held pass is pushed at once and the page reads again', async () => {
  const h = harness();
  await h.tp.refresh();
  await h.tp.serverLog({ source: 'backend', stream: 'stderr', line: BOOT });
  assert.equal(h.pushes.length, 2);
  assert.equal(h.pushes[1].body.pass.token, TOKEN);
  assert.deepEqual(h.hosted, [MINT], 'pushed, not minted');
  assert.equal(h.switched, 2);
});

test('any other line, a runner\'s line, or a boot before anything was pushed does nothing', async () => {
  const h = harness();
  await h.tp.serverLog({ source: 'backend', stream: 'stderr', line: BOOT });
  assert.equal(h.pushes.length, 0, 'nothing held yet: the first refresh pushes');
  await h.tp.refresh();
  await h.tp.serverLog({ source: 'backend', stream: 'stderr', line: '[INFO] Listening at: http://127.0.0.1:5000' });
  await h.tp.serverLog({ source: 'runner:3', stream: 'stderr', line: BOOT });
  assert.equal(h.pushes.length, 1);
});

test('a worker boot while signed out pushes signed-out again, never an old pass', async () => {
  const h = harness();
  await h.tp.refresh();
  await h.tp.signedOut();
  await h.tp.serverLog({ source: 'backend', stream: 'stderr', line: BOOT });
  assert.deepEqual(h.pushes.at(-1).body, { workspace: null, pass: null, reason: 'signed_out', others: [] });
});
