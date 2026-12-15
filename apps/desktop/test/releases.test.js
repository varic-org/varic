// The release feed's shape (lib/releases.js): platform keys, and releases.json — every version
// ever published, newest first — as release-ui.mjs writes it on each release.
//
// Run: npm test --prefix apps/desktop
const { test } = require('node:test');
const assert = require('node:assert/strict');

const { PLATFORMS, platformKey, versionDir, addRelease } = require('../lib/releases');

const files = (v, sha = 'aa') => ({ 'macos-arm64': { file: PLATFORMS['macos-arm64'](v, 'varic'), path: `${versionDir(v)}/${PLATFORMS['macos-arm64'](v, 'varic')}`, sha256: sha, size: 10 } });
const entry = (version, date = '2026-11-02', sha) => ({ version, date, files: files(version, sha) });

test('platformKey: the five builds a release ships, null elsewhere', () => {
  assert.equal(platformKey('darwin', 'arm64'), 'macos-arm64');
  assert.equal(platformKey('darwin', 'x64'), 'macos-x64');
  assert.equal(platformKey('linux', 'x64'), 'linux-x64');
  assert.equal(platformKey('linux', 'arm64'), 'linux-arm64');
  assert.equal(platformKey('win32', 'x64'), 'windows-x64');
  assert.equal(platformKey('win32', 'arm64'), null);
  assert.equal(platformKey('freebsd', 'x64'), null);
  assert.equal(platformKey('linux', 'constructor'), null);
});

test('PLATFORMS names the files release.sh publishes, under the lane\'s artifact name', () => {
  assert.equal(PLATFORMS['macos-arm64']('1.2.3', 'varic-uat'), 'varic-uat-1.2.3-arm64.dmg');
  assert.deepEqual(Object.fromEntries(Object.entries(PLATFORMS).map(([k, f]) => [k, f('1.2.3', 'varic')])), {
    'macos-arm64': 'varic-1.2.3-arm64.dmg',
    'macos-x64': 'varic-1.2.3-x64.dmg',
    'linux-x64': 'varic-1.2.3-x86_64.AppImage',
    'linux-arm64': 'varic-1.2.3-arm64.AppImage',
    'windows-x64': 'varic-1.2.3-x64-setup.exe',
  });
  assert.equal(versionDir('1.2.3'), 'v/1.2.3');
});

test('addRelease: the first release starts the list', () => {
  assert.deepEqual(addRelease(null, entry('0.2.47')), { releases: [entry('0.2.47')] });
});

test('addRelease: newest first by version, not by when it was published', () => {
  let idx = addRelease(null, entry('0.2.9'));
  idx = addRelease(idx, entry('0.2.47'));
  idx = addRelease(idx, entry('0.2.10', '2026-11-03'));
  idx = addRelease(idx, entry('0.3.0-rc.1'));
  assert.deepEqual(idx.releases.map((r) => r.version), ['0.3.0-rc.1', '0.2.47', '0.2.10', '0.2.9']);
});

test('addRelease: a re-run with the same files keeps the date (byte-identical); other bytes replace it', () => {
  const idx = addRelease(addRelease(null, entry('0.2.46')), entry('0.2.47', '2026-11-02'));
  const again = addRelease(idx, entry('0.2.47', '2026-11-05'));
  assert.equal(JSON.stringify(again), JSON.stringify(idx));
  const republished = addRelease(idx, entry('0.2.47', '2026-11-05', 'bb'));
  assert.equal(republished.releases.length, 2);
  assert.deepEqual(republished.releases[0], entry('0.2.47', '2026-11-05', 'bb'));
});

test('addRelease: refuses an index it cannot read rather than overwrite the history', () => {
  for (const bad of [{}, { releases: {} }, [], 'x', 0]) assert.throws(() => addRelease(bad, entry('0.2.47')), /releases\.json/);
});
