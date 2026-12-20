// The public app has no default server (lib/environments.js): until the person connects one,
// lib/server.js resolves to NO server — not an error, not locked — and connecting, switching,
// listing and forgetting all work without a default. The welcome page is serverchoose_welcome's.
//
// Run: npm test --prefix apps/desktop
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('fs');
const os = require('os');
const path = require('path');

const server = require('../lib/server');
const { resolveEnvironment } = require('../lib/environments');

const PROD = resolveEnvironment('production', { VARIC_LANE_PRODUCTION_OTA_BASE: 'https://varic.example/desktop' });
const ACME = 'https://varic.acme.com';
let n = 0;
const fresh = () => `https://varic-${(n += 1)}.none.example`;

function base(t) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'varic-none-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  return dir;
}

function deps(t, { dir = base(t), response = 1 } = {}) {
  const asked = [];
  const relaunched = [];
  return {
    asked, relaunched, dir,
    deps: {
      baseDir: dir,
      server: server.resolve({ baseDir: dir, fallback: PROD }),
      dialog: { showMessageBox: async (win, opts) => { asked.push(opts); return { response }; } },
      win: { id: 'main' },
      relaunch: () => relaunched.push(true),
      fetchFn: async () => new Response(JSON.stringify({ version: '1.2.3' })),
    },
  };
}

test('nothing stored and no default: no server, not locked, no error, its own app updates', (t) => {
  const row = server.resolve({ baseDir: base(t), fallback: PROD });
  assert.deepEqual([row.origin, row.apiUrl, row.host, row.locked, row.via, row.isDefault, row.defaultOrigin], [null, null, '', false, 'none', false, null]);
  assert.equal(row.error, undefined);
  assert.equal(row.uiManifestUrl, null);
  assert.equal(row.releasesBase, 'https://varic.example/desktop', 'the build feed, for the version block');
  assert.equal(server.needsServer(row), true);
  assert.equal(server.shellFeed(row, null), 'https://varic.example/desktop/shell-manifest.json', 'Local alone still updates');
  assert.deepEqual(server.describe(row), { origin: null, host: '', locked: false });
  for (const key of ['isCloud', 'cloudOrigin']) assert.ok(!(key in row), key);
});

test('a broken managed value is locked, not "needs a server"; a stored server wins', (t) => {
  assert.equal(server.needsServer(server.resolve({ baseDir: base(t), fallback: PROD, managed: 'garbage' })), false);
  const dir = base(t);
  server.remember(dir, ACME, 'chooser');
  const row = server.resolve({ baseDir: dir, fallback: PROD });
  assert.deepEqual([row.origin, row.via, row.isDefault, server.needsServer(row)], [ACME, 'chooser', false, false]);
  assert.equal(row.uiManifestUrl, `${ACME}/desktop/ui-manifest.json`);
  assert.equal(server.shellFeed(row, '1.2.3'), 'https://varic.example/desktop/v/1.2.3/shell-manifest.json', 'follows its server');
});

test('a corrupt or invalid server.json is no server: the welcome again', (t) => {
  const dir = base(t);
  for (const junk of ['{not json', '[]', '{"origin":"http://varic.acme.com"}', '{"origin":"https://10.0.0.5"}']) {
    fs.writeFileSync(path.join(dir, server.FILE), junk);
    assert.equal(server.needsServer(server.resolve({ baseDir: dir, fallback: PROD })), true, junk);
  }
});

test('nameOf never throws, and names a server by its host', () => {
  assert.equal(server.nameOf(null, {}), '');
  assert.equal(server.nameOf(ACME, {}), 'varic.acme.com');
});

test('list and forget with no default: nothing "always listed"', (t) => {
  const dir = base(t);
  assert.deepEqual(server.list(dir, server.resolve({ baseDir: dir, fallback: PROD })), []);
  server.remember(dir, 'https://beta.example', 'chooser');
  server.remember(dir, ACME, 'switch');
  const row = server.resolve({ baseDir: dir, fallback: PROD });
  assert.deepEqual(server.list(dir, row).map((s) => [s.origin, s.current, s.isDefault]), [[ACME, true, false], ['https://beta.example', false, false]]);
  assert.deepEqual(server.forget(dir, row, 'https://beta.example'), { ok: true });
});

test('connect with no server: check, confirm, remember, relaunch', async (t) => {
  const { asked, relaunched, dir, deps: d } = deps(t);
  const origin = fresh();
  assert.deepEqual(await server.connectTo(origin, { ...d, via: 'chooser' }), { ok: true });
  assert.deepEqual(asked.map((o) => o.message), ['Connect Varic to this server?']);
  assert.equal(relaunched.length, 1);
  assert.deepEqual([server.readStore(dir).origin, server.readStore(dir).via], [origin, 'chooser']);
});

test('with no server, a server used before is a Switch that says no "data stays" line', async (t) => {
  const dir = base(t);
  server.remember(dir, ACME, 'chooser');
  fs.writeFileSync(path.join(dir, server.FILE), JSON.stringify({ ...server.readStore(dir), origin: null }));
  const { asked, relaunched, deps: d } = deps(t, { dir });
  assert.equal(d.server.origin, null);
  assert.deepEqual(await server.connectTo(ACME, d), { ok: true });
  assert.equal(asked[0].message, 'Switch to varic.acme.com?');
  assert.doesNotMatch(asked[0].detail, /data stays/);
  assert.equal(relaunched.length, 1);
});
