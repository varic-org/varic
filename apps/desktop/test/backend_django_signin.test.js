// One-click Claude sign-in for the WORKSPACE (just me, on this computer): MAIN captures the
// token and PUTs it to the local backend's workspace key route. The token is never returned
// to the renderer and never logged. `claude setup-token` is a stand-in here.
const { test } = require('node:test');
const assert = require('node:assert');

const django = require('../lib/backend/django');
const tokencapture = require('../lib/tokencapture');
const signin = require('../lib/backend/signin');
const { makeCtx, signInOk, started } = require('./backend_django_kit');

const TOK = 'sk-ant-oat01-WORKSPACE_captured';
const real = tokencapture.captureSetupToken;
function fakeCapture(impl) { tokencapture.captureSetupToken = impl; return () => { tokencapture.captureSetupToken = real; }; }

test('workspace sign-in: captured in MAIN, PUT to the workspace key route, never returned', async () => {
  const restore = fakeCapture(async () => ({ ok: true, token: TOK }));
  const { ctx, server } = await started({
    'POST /api/devtools/auth/local-session/': signInOk,
    'PUT /api/devtools/workspaces/3/ai-keys/': () => [200, { keys: [{ provider: 'subscription', label: 'Claude subscription' }] }],
  });
  try {
    const res = await django.ipc.generateWorkspaceSubscriptionToken(ctx, { workspaceId: 3 });
    assert.deepEqual(res, { ok: true });
    const puts = server.seen.filter((r) => r.method === 'PUT');
    assert.deepEqual(puts.map((r) => [r.url, JSON.parse(r.body)]), [['/api/devtools/workspaces/3/ai-keys/', { keys: { subscription: TOK } }]]);
    assert.ok(!JSON.stringify(res).includes('sk-ant'));
    assert.ok(!ctx.logs.join('\n').includes('sk-ant'));
  } finally { restore(); await server.close(); }
});

test('workspace sign-in: a refused or unheld write is an error, never a tick, and carries no token', async () => {
  const restore = fakeCapture(async () => ({ ok: true, token: TOK }));
  let answer = [400, { detail: 'nope' }];
  const { ctx, server } = await started({
    'POST /api/devtools/auth/local-session/': signInOk,
    'PUT /api/devtools/workspaces/3/ai-keys/': () => answer,
  });
  try {
    assert.deepEqual(await django.ipc.generateWorkspaceSubscriptionToken(ctx, { workspaceId: 3 }),
      { ok: false, error: 'The token was not saved: HTTP 400 — nope' });
    answer = [200, { keys: [] }];
    assert.deepEqual(await django.ipc.generateWorkspaceSubscriptionToken(ctx, { workspaceId: 3 }),
      { ok: false, error: 'The token was not saved: the local server did not store it.' });
  } finally { restore(); await server.close(); }
});

test('workspace sign-in: a failed capture passes its sanitized reason and code, and stores nothing', async () => {
  const restore = fakeCapture(async () => ({ ok: false, reason: 'Sign-in is not available on Windows.', code: 'unsupported' }));
  const { ctx, server } = await started({ 'POST /api/devtools/auth/local-session/': signInOk });
  try {
    assert.deepEqual(await django.ipc.generateWorkspaceSubscriptionToken(ctx, { workspaceId: 3 }),
      { ok: false, error: 'Sign-in is not available on Windows.', code: 'unsupported' });
    assert.equal(server.seen.filter((r) => r.method === 'PUT').length, 0);
  } finally { restore(); await server.close(); }
});

test('workspace sign-in refuses a bad id before it starts anything', async () => {
  let ran = false;
  const restore = fakeCapture(async () => { ran = true; return { ok: true, token: TOK }; });
  try {
    const ctx = makeCtx();
    for (const bad of [0, -1, 1.5, '3', '../x', null, undefined, 2 ** 53]) {
      assert.deepEqual(await django.ipc.generateWorkspaceSubscriptionToken(ctx, { workspaceId: bad }), { ok: false, error: 'Invalid workspaceId.' });
    }
    assert.deepEqual(await django.ipc.generateWorkspaceSubscriptionToken(ctx, { workspaceId: 3 }), { ok: false, error: 'Services not running.' });
    assert.equal(ran, false);
  } finally { restore(); }
});

test('workspace sign-in: cancel aborts the open capture; a second one waits its turn', async () => {
  let signal;
  const restore = fakeCapture(({ signal: s }) => new Promise((resolve) => {
    signal = s;
    s.addEventListener('abort', () => resolve({ ok: false, reason: 'Cancelled.', code: 'aborted' }));
  }));
  const { ctx, server } = await started({ 'POST /api/devtools/auth/local-session/': signInOk });
  try {
    const open = django.ipc.generateWorkspaceSubscriptionToken(ctx, { workspaceId: 3 });
    await new Promise((r) => setImmediate(r));
    assert.deepEqual(await django.ipc.generateWorkspaceSubscriptionToken(ctx, { workspaceId: 3 }),
      { ok: false, error: 'Already connecting — finish or cancel the open one first.' });
    assert.deepEqual(await django.ipc.cancelWorkspaceSubscriptionToken(ctx, { workspaceId: 3 }), { ok: true });
    assert.equal(signal.aborted, true);
    assert.deepEqual(await open, { ok: false, error: 'Cancelled.', code: 'aborted' });
    assert.deepEqual(await django.ipc.cancelWorkspaceSubscriptionToken(ctx, { workspaceId: 3 }), { ok: true }, 'idempotent');
    assert.equal(server.seen.filter((r) => r.method === 'PUT').length, 0);
  } finally { restore(); await server.close(); }
});

test('a project sign-in and a workspace sign-in with the same number never share a slot', async () => {
  const signals = [];
  const restore = fakeCapture(({ signal }) => new Promise((resolve) => {
    signals.push(signal);
    signal.addEventListener('abort', () => resolve({ ok: false, reason: 'Cancelled.' }));
  }));
  const { ctx, server } = await started({ 'POST /api/devtools/auth/local-session/': signInOk });
  try {
    const ws = django.ipc.generateWorkspaceSubscriptionToken(ctx, { workspaceId: 3 });
    const pj = django.ipc.generateSubscriptionToken(ctx, { projectId: 3 });
    await new Promise((r) => setImmediate(r));
    assert.equal(signals.length, 2);
    await django.ipc.cancelSubscriptionToken(ctx, { projectId: 3 });
    assert.deepEqual(signals.map((s) => s.aborted), [false, true]);
    await django.ipc.cancelWorkspaceSubscriptionToken(ctx, { workspaceId: 3 });
    await Promise.all([ws, pj]);
  } finally { restore(); await server.close(); }
});

// The sign-in is the workspace's it started in (R613): a switch while the browser is open lands
// nothing in the workspace switched to.
test('workspace sign-in: a workspace switched while signing in saves nothing and says so', async () => {
  let done;
  const restore = fakeCapture(() => new Promise((resolve) => { done = resolve; }));
  const { ctx, server } = await started({
    'POST /api/devtools/auth/local-session/': signInOk,
    'PUT /api/devtools/workspaces/3/ai-keys/': () => [200, { keys: [{ provider: 'subscription', label: 'Claude subscription' }] }],
  });
  let holding = 7;
  ctx.holdingWorkspace = () => holding;
  try {
    const open = django.ipc.generateWorkspaceSubscriptionToken(ctx, { workspaceId: 3 });
    await new Promise((r) => setImmediate(r));
    holding = 9;
    done({ ok: true, token: TOK });
    assert.deepEqual(await open, { ok: false, error: signin.SWITCHED });
    assert.equal(server.seen.filter((r) => r.method === 'PUT').length, 0);
  } finally { restore(); await server.close(); }
});
