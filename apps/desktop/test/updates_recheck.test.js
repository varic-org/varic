// The shell update check runs again while the app is open (lib/updates.js): every RECHECK_MS
// and on window focus (at most once a FOCUS_GAP_MS), never two at once, each reading the
// server's version afresh — a server deployed while Varic is open shows its new version and
// offers Update within a minute or two. The page is told the version as it changes.
//
// Run: node --test test/updates_recheck.test.js
const { test } = require('node:test');
const assert = require('node:assert/strict');

const updates = require('../lib/updates');

const MANIFEST = 'https://varic.example/desktop/shell-manifest.json';
const tick = () => new Promise((r) => setImmediate(r));
const settle = async () => { for (let i = 0; i < 20; i += 1) await tick(); };

/** A packaged app on the default server; `fetch` answers the server's version as `s.version`. */
function rig(t, { hold = false } = {}) {
  const s = { version: '1.0.0', asked: 0, manifests: 0, sent: [], seen: [], held: [] };
  const real = globalThis.fetch;
  globalThis.fetch = async (url) => {
    if (String(url).endsWith('/api/version/')) {
      s.asked += 1;
      if (hold) await new Promise((r) => s.held.push(r));
      if (s.version === 'down') throw new Error('ECONNREFUSED');
      return new Response(JSON.stringify({ version: s.version }), { status: 200, headers: { 'content-type': 'application/json' } });
    }
    s.manifests += 1;
    return new Response('', { status: 404 });
  };
  t.after(() => { globalThis.fetch = real; });
  s.ctx = {
    packaged: true,
    apiUrl: `https://varic-${Math.random().toString(36).slice(2)}.example`,
    server: { isDefault: true, shellManifestUrl: MANIFEST },
    shellManifestUrl: MANIFEST,
    appVersion: '1.0.0',
    shellContractVersion: 23,
    lane: 'prod',
    shellCacheDir: null,
    log: () => {},
    send: (channel, payload) => s.sent.push([channel, payload]),
    onServerVersion: (facts) => s.seen.push(facts.version),
  };
  return s;
}

test('a check at launch, then again every RECHECK_MS, the timer never holding the app open', async (t) => {
  t.mock.timers.enable({ apis: ['setInterval'] });
  const s = rig(t);
  updates.scheduleShellUpdateCheck(s.ctx);
  await settle();
  assert.equal(s.asked, 1);
  t.mock.timers.tick(updates.RECHECK_MS - 1);
  await settle();
  assert.equal(s.asked, 1);
  t.mock.timers.tick(1);
  await settle();
  assert.equal(s.asked, 2);
  // A start again (Restart) checks again but arms no second timer.
  updates.scheduleShellUpdateCheck(s.ctx);
  await settle();
  assert.equal(s.asked, 3);
  t.mock.timers.tick(updates.RECHECK_MS);
  await settle();
  assert.equal(s.asked, 4);
});

test('each check reads the server version fresh, and the page is told when it moves', async (t) => {
  t.mock.timers.enable({ apis: ['setInterval'] });
  const s = rig(t);
  updates.scheduleShellUpdateCheck(s.ctx);
  await settle();
  s.version = '1.0.1';
  t.mock.timers.tick(updates.RECHECK_MS);
  await settle();
  t.mock.timers.tick(updates.RECHECK_MS);
  await settle();
  assert.equal(s.asked, 3, 'never the version this launch remembered');
  assert.deepEqual(s.sent.filter(([c]) => c === updates.SERVER_VERSION_CHANNEL).map(([, f]) => f.version), ['1.0.0', '1.0.1']);
  assert.deepEqual(s.seen, ['1.0.0', '1.0.1']);
});

test('window focus checks again, at most once a FOCUS_GAP_MS', async (t) => {
  t.mock.timers.enable({ apis: ['setInterval'] });
  const s = rig(t);
  updates.scheduleShellUpdateCheck(s.ctx);
  await settle();
  const at = Date.now();
  updates.shellUpdateOnFocus(s.ctx, at + 1000);
  await settle();
  assert.equal(s.asked, 1, 'too soon after the launch check');
  updates.shellUpdateOnFocus(s.ctx, at + updates.FOCUS_GAP_MS + 1);
  await settle();
  assert.equal(s.asked, 2);
  updates.shellUpdateOnFocus(s.ctx, at + updates.FOCUS_GAP_MS + 2);
  await settle();
  assert.equal(s.asked, 2);
});

test('no check starts while one is still running', async (t) => {
  t.mock.timers.enable({ apis: ['setInterval'] });
  const s = rig(t, { hold: true });
  updates.scheduleShellUpdateCheck(s.ctx);
  await settle();
  assert.equal(s.asked, 1);
  t.mock.timers.tick(updates.RECHECK_MS);
  updates.shellUpdateOnFocus(s.ctx, Date.now() + updates.FOCUS_GAP_MS * 10);
  await settle();
  assert.equal(s.asked, 1);
  s.held.shift()();
  await settle();
  t.mock.timers.tick(updates.RECHECK_MS);
  await settle();
  assert.equal(s.asked, 2);
  s.held.shift()();
  await settle();
});

test('no feed (from source, no variable): the server version is still re-read, no manifest is asked', async (t) => {
  t.mock.timers.enable({ apis: ['setInterval'] });
  const s = rig(t);
  s.ctx.packaged = false;
  updates.scheduleShellUpdateCheck(s.ctx);
  await settle();
  assert.equal(s.asked, 1);
  t.mock.timers.tick(updates.RECHECK_MS);
  await settle();
  updates.shellUpdateOnFocus(s.ctx, Date.now() + updates.FOCUS_GAP_MS * 10);
  await settle();
  assert.equal(s.asked, 3);
  assert.equal(s.manifests, 0);
});

// Down, then back on the SAME version: the page must leave "offline" again, so unreachable is
// told like a version is.
test('unreachable is told, and so is the version when the server answers again', async (t) => {
  const s = rig(t);
  const told = () => s.sent.filter(([c]) => c === updates.SERVER_VERSION_CHANNEL).map(([, f]) => f.version || 'offline');
  await updates.readServerVersion(s.ctx);
  s.version = 'down';
  assert.deepEqual(await updates.readServerVersion(s.ctx), { offline: true });
  await updates.readServerVersion(s.ctx);
  s.version = '1.0.0';
  await updates.readServerVersion(s.ctx);
  assert.deepEqual(told(), ['1.0.0', 'offline', '1.0.0']);
  assert.deepEqual(s.seen, ['1.0.0', '1.0.0'], 'the strip is told versions only');
});

test('reads that overlap share one request: a stale answer never lands last', async (t) => {
  const s = rig(t, { hold: true });
  const a = updates.readServerVersion(s.ctx);
  const b = updates.readServerVersion(s.ctx);
  await settle();
  assert.equal(s.asked, 1);
  s.held.shift()();
  assert.equal(await a, await b);
  updates.readServerVersion(s.ctx);
  await settle();
  assert.equal(s.asked, 2, 'settled: the next read asks again');
  s.held.shift()();
  await settle();
});

test('readServerVersion: fresh, told on change only, and handed back', async (t) => {
  const s = rig(t);
  assert.equal((await updates.readServerVersion(s.ctx)).version, '1.0.0');
  assert.equal((await updates.readServerVersion(s.ctx)).version, '1.0.0');
  s.version = '1.1.0';
  assert.equal((await updates.readServerVersion(s.ctx)).version, '1.1.0');
  assert.equal(s.asked, 3);
  assert.deepEqual(s.seen, ['1.0.0', '1.1.0']);
});

// A re-check of the version already downloaded keeps it ready: no flicker back to "available",
// no second download, no re-hash of the installer.
test('a re-check of an update already downloaded keeps it ready and fetches nothing', async (t) => {
  const shellUpdate = require('../lib/shell-update');
  t.mock.timers.enable({ apis: ['setInterval'] });
  const s = rig(t);
  const downloads = [];
  const pushed = [];
  t.mock.method(shellUpdate, 'checkShellUpdateAvailable', async () => ({ available: true, version: '8.8.8' }));
  t.mock.method(shellUpdate, 'checkForShellUpdate', async () => { downloads.push(1); return { updated: true, version: '8.8.8' }; });
  t.mock.method(shellUpdate, 'readStagedUpdate', () => ({ version: '8.8.8', dmgPath: '/c/x.dmg', sha256: 'x' }));
  Object.assign(s.ctx, {
    shellCacheDir: '/c', refreshTray: () => {}, Notification: { isSupported: () => false },
    win: { isDestroyed: () => false, webContents: { send: (ch, v) => pushed.push([ch, v]) } },
  });
  updates.scheduleShellUpdateCheck(s.ctx);
  await settle();
  assert.deepEqual(updates.shellUpdateAvailable(), { version: '8.8.8', ready: true });
  assert.equal(downloads.length, 1);
  pushed.length = 0;
  t.mock.timers.tick(updates.RECHECK_MS);
  await settle();
  assert.equal(downloads.length, 1);
  assert.deepEqual(pushed, [], 'nothing changed, nothing said');
  assert.deepEqual(updates.shellUpdateAvailable(), { version: '8.8.8', ready: true });
});
