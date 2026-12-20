const { test } = require('node:test');
const assert = require('node:assert');
const fs = require('fs');
const os = require('os');
const path = require('path');
const crypto = require('crypto');
const { execFileSync } = require('child_process');

const hosted = require('../lib/hosted');

const ENTRY = ['node_modules', 'mongodb-mcp-server', 'dist', 'index.js'];

// A real .tgz of a tree shaped like the published one, built with the system tar.
function tarball(root) {
  const src = path.join(root, 'src');
  fs.mkdirSync(path.join(src, ...ENTRY.slice(0, -1)), { recursive: true });
  fs.writeFileSync(path.join(src, ...ENTRY), 'import "./esm/index.js";\n');
  fs.writeFileSync(path.join(src, 'package.json'), '{}');
  const file = path.join(root, 'server.tgz');
  execFileSync('tar', ['-czf', file, '-C', src, 'package.json', 'node_modules']);
  const bytes = fs.readFileSync(file);
  return { bytes, sha256: crypto.createHash('sha256').update(bytes).digest('hex') };
}

function setup() {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'varic-hosted-'));
  const { bytes, sha256 } = tarball(root);
  const dataDir = path.join(root, 'data');
  const pin = { version: '9.9.9', sha256 };
  const urls = [];
  const fetchFn = async (url) => {
    urls.push(url);
    return { ok: true, status: 200, arrayBuffer: async () => bytes };
  };
  return { root, dataDir, pin, bytes, urls, fetchFn };
}

const install = (s, extra = {}) =>
  hosted.installMongodb({ dataDir: s.dataDir, releasesBase: 'https://feed.example/desktop/', fetchFn: s.fetchFn, pin: s.pin, ...extra });

// What install may leave in <dataDir>/hosted besides the finished server: nothing.
const leftovers = (s) => (fs.existsSync(path.join(s.dataDir, 'hosted')) ? fs.readdirSync(path.join(s.dataDir, 'hosted')) : []);

test('the pinned server: version and sha256 are cli_versions.env\'s (test_cli_version_lockstep)', () => {
  assert.match(hosted.MONGODB.version, /^\d+\.\d+\.\d+$/);
  assert.match(hosted.MONGODB.sha256, /^[0-9a-f]{64}$/);
});

test('a good download installs under <dataDir>/hosted/mongodb-<version>, from the feed', async () => {
  const s = setup();
  const res = await install(s);
  assert.deepStrictEqual(res, { ok: true, dir: path.join(s.dataDir, 'hosted', 'mongodb-9.9.9'), reason: 'installed' });
  assert.deepStrictEqual(s.urls, ['https://feed.example/desktop/hosted/mongodb-mcp-server-9.9.9.tgz']);
  assert.ok(fs.existsSync(path.join(res.dir, ...ENTRY)));
  assert.deepStrictEqual(leftovers(s), ['mongodb-9.9.9']);
});

test('a second call is a no-op: no download', async () => {
  const s = setup();
  await install(s);
  const res = await install(s);
  assert.strictEqual(res.ok, true);
  assert.strictEqual(res.reason, 'already installed');
  assert.strictEqual(s.urls.length, 1);
});

test('calls at once share one download', async () => {
  const s = setup();
  const [a, b] = await Promise.all([install(s), install(s)]);
  assert.strictEqual(a.ok && b.ok, true);
  assert.strictEqual(s.urls.length, 1);
});

test('a bad sha256 is refused before anything is extracted, and leaves nothing', async () => {
  const s = setup();
  let extracted = false;
  const res = await install(s, {
    pin: { ...s.pin, sha256: '0'.repeat(64) },
    extractFn: () => { extracted = true; },
  });
  assert.strictEqual(res.ok, false);
  assert.match(res.reason, /sha256/);
  assert.strictEqual(extracted, false);
  assert.deepStrictEqual(leftovers(s), []);
});

test('a download cut short (fewer bytes, or the body failing) leaves nothing', async () => {
  const s = setup();
  const short = async () => ({ ok: true, status: 200, arrayBuffer: async () => s.bytes.subarray(0, 100) });
  const res = await install(s, { fetchFn: short });
  assert.strictEqual(res.ok, false);
  assert.match(res.reason, /sha256/);
  assert.deepStrictEqual(leftovers(s), []);

  const broken = async () => ({ ok: true, status: 200, arrayBuffer: async () => { throw new Error('socket hang up'); } });
  const res2 = await install(s, { fetchFn: broken });
  assert.deepStrictEqual(res2, { ok: false, reason: 'socket hang up' });
  assert.deepStrictEqual(leftovers(s), []);
});

test('an HTTP error says so and leaves nothing', async () => {
  const s = setup();
  const res = await install(s, { fetchFn: async () => ({ ok: false, status: 404 }) });
  assert.deepStrictEqual(res, { ok: false, reason: 'download failed: HTTP 404' });
  assert.deepStrictEqual(leftovers(s), []);
});

test('an extract that fails half-way leaves nothing', async () => {
  const s = setup();
  const res = await install(s, {
    extractFn: (file, dest) => {
      fs.writeFileSync(path.join(dest, 'half'), 'x');
      throw new Error('tar: truncated');
    },
  });
  assert.deepStrictEqual(res, { ok: false, reason: 'tar: truncated' });
  assert.deepStrictEqual(leftovers(s), []);
});

test('what a killed earlier attempt left is cleared, and the install goes through', async () => {
  const s = setup();
  const partial = path.join(s.dataDir, 'hosted', '.mongodb-9.9.9.partial');
  fs.mkdirSync(path.join(partial, 'tree'), { recursive: true });
  fs.writeFileSync(path.join(partial, 'server.tgz'), 'half');
  const res = await install(s);
  assert.strictEqual(res.ok, true);
  assert.deepStrictEqual(leftovers(s), ['mongodb-9.9.9']);
});

test('no release feed: refused, nothing fetched', async () => {
  const s = setup();
  const res = await install(s, { releasesBase: null });
  assert.strictEqual(res.ok, false);
  assert.match(res.reason, /no release feed/);
  assert.strictEqual(s.urls.length, 0);
});

test('hostedEnv: this app\'s own Node runs the server, from the data dir', () => {
  assert.deepStrictEqual(hosted.hostedEnv('/data/backend', '/Applications/Varic.app/Contents/MacOS/Varic'), {
    VARIC_HOSTED_NODE: '/Applications/Varic.app/Contents/MacOS/Varic',
    VARIC_HOSTED_NODE_IS_ELECTRON: '1',
    VARIC_HOSTED_MONGODB_DIR: path.join('/data/backend', 'hosted', `mongodb-${hosted.MONGODB.version}`),
  });
});

test('tarballUrl replaces the feed address, and the pinned sha256 still applies', async () => {
  const s = setup();
  const res = await hosted.installMongodb({ dataDir: s.dataDir, tarballUrl: 'http://127.0.0.1:9/local.tgz', fetchFn: s.fetchFn, pin: s.pin });
  assert.strictEqual(res.ok, true);
  assert.deepStrictEqual(s.urls, ['http://127.0.0.1:9/local.tgz']);
  const bad = setup();
  const refused = await hosted.installMongodb({ dataDir: bad.dataDir, tarballUrl: 'http://127.0.0.1:9/local.tgz', fetchFn: bad.fetchFn, pin: { ...bad.pin, sha256: '0'.repeat(64) } });
  assert.deepStrictEqual(refused, { ok: false, reason: 'download refused: its sha256 is not the pinned one' });
});

const ipcHosted = require('../lib/ipc-hosted');

process.resourcesPath = process.resourcesPath || '/Resources'; // a packaged ctx's `paths` reads it

function ipcCall(ctx, args, env = {}) {
  const calls = [];
  const install = async (opts) => { calls.push(opts); return { ok: true, dir: 'x', reason: 'installed' }; };
  return ipcHosted.installHosted({ appRoot: __dirname, dataDir: '/data/app', server: { releasesBase: 'https://feed.example/' }, ...ctx }, args, env, install)
    .then((res) => ({ res, calls }));
}

test('install-hosted: MongoDB from the server\'s feed into the backend data dir', async () => {
  const { res, calls } = await ipcCall({ packaged: true }, { id: 'mongodb' }, { [ipcHosted.TARBALL_ENV]: 'http://evil/x.tgz' });
  assert.strictEqual(res.ok, true);
  assert.deepStrictEqual(calls, [{ dataDir: path.join('/data/app', 'backend'), releasesBase: 'https://feed.example/', tarballUrl: undefined }]);
});

test('install-hosted: the tarball override counts in a dev build only', async () => {
  const { calls } = await ipcCall({ packaged: false }, { id: 'mongodb' }, { [ipcHosted.TARBALL_ENV]: 'http://127.0.0.1:8765/m.tgz' });
  assert.strictEqual(calls[0].tarballUrl, 'http://127.0.0.1:8765/m.tgz');
});

test('install-hosted: any other id is refused, nothing downloaded', async () => {
  const { res, calls } = await ipcCall({ packaged: true }, { id: '../../etc' });
  assert.deepStrictEqual(res, { ok: false, reason: 'Varic does not run that server here.' });
  assert.deepStrictEqual(calls, []);
});
