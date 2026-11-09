// The host context handed to every lib/* sibling — the two properties that are
// silent when broken:
//
//  1. LATE BINDING. `win`/`supervisor`/`runtime`/`hostToken`/`lastSnapshot` are
//     written by main.js long after the context is built. A factory that copied
//     the values would freeze the boot-time `null` forever and every sibling
//     would answer "Services not running" while the app was plainly running.
//  2. SELF-REFERENCE. `refreshTray`/`openDownloadPage` hop back into menus.js
//     with the SAME ctx. Inside a factory the object does not exist yet, so a
//     naive literal would close over `undefined` and the tray would stop
//     updating without erroring.
//
// Run: npm test --prefix apps/desktop

const test = require('node:test');
const assert = require('node:assert/strict');

const hostctx = require('../lib/hostctx');
const menus = require('../lib/menus');

const deps = (over = {}) => ({
  appRoot: '/app',
  appDir: '/data',
  getWin: () => null,
  getSupervisor: () => null,
  getRuntime: () => null,
  getHostToken: () => null,
  getLastSnapshot: () => null,
  ...over,
});

test('plain values pass straight through', () => {
  const ctx = hostctx.makeHostContext(deps({ appDir: '/data', packaged: true, Tray: 'TRAY' }));
  assert.equal(ctx.appRoot, '/app');
  assert.equal(ctx.appDir, '/data');
  assert.equal(ctx.packaged, true);
  assert.equal(ctx.Tray, 'TRAY');
});

test('the reader functions are NOT copied onto the context as-is', () => {
  const ctx = hostctx.makeHostContext(deps());
  for (const k of ['getWin', 'getSupervisor', 'getRuntime', 'getHostToken', 'getLastSnapshot']) {
    assert.equal(ctx[k], undefined, `${k} must not leak onto ctx — siblings read the getter`);
  }
});

test('every getter re-reads its source on EVERY access', () => {
  let win = null;
  let supervisor = null;
  let runtime = null;
  let hostToken = null;
  let lastSnapshot = null;
  const ctx = hostctx.makeHostContext(deps({
    getWin: () => win,
    getSupervisor: () => supervisor,
    getRuntime: () => runtime,
    getHostToken: () => hostToken,
    getLastSnapshot: () => lastSnapshot,
  }));

  assert.equal(ctx.win, null);
  assert.equal(ctx.supervisor, null);
  assert.equal(ctx.runtime, null);
  assert.equal(ctx.hostToken, null);
  assert.equal(ctx.lastSnapshot, null);

  // main.js writes them later (createWindow / startServices).
  win = { id: 1 };
  supervisor = { snapshot: () => ({}) };
  runtime = { port: 51000 };
  hostToken = 'abc';
  lastSnapshot = { orchestrator: { status: 'running' } };

  assert.equal(ctx.win, win);
  assert.equal(ctx.supervisor, supervisor);
  assert.equal(ctx.runtime, runtime);
  assert.equal(ctx.hostToken, 'abc');
  assert.deepEqual(ctx.lastSnapshot, { orchestrator: { status: 'running' } });
});

test('refreshTray and openDownloadPage hand menus.js the BUILT context', (t) => {
  const seen = [];
  t.mock.method(menus, 'refreshTray', (c) => seen.push(['tray', c]));
  t.mock.method(menus, 'openDownloadPage', (c) => seen.push(['download', c]));

  const ctx = hostctx.makeHostContext(deps());
  ctx.refreshTray();
  ctx.openDownloadPage();

  assert.deepEqual(seen.map((s) => s[0]), ['tray', 'download']);
  assert.equal(seen[0][1], ctx, 'refreshTray closed over something other than the built ctx');
  assert.equal(seen[1][1], ctx, 'openDownloadPage closed over something other than the built ctx');
});

// The prose above says `require('electron')`, as three other lib/ modules do, so
// the check is per CODE line — the same thing the grep invariant means.
test('the module is Electron-free', () => {
  const src = require('fs').readFileSync(require.resolve('../lib/hostctx'), 'utf8');
  const code = src.split('\n').filter((l) => !l.trimStart().startsWith('//'));
  assert.deepEqual(code.filter((l) => l.includes("require('electron')")), []);
});
