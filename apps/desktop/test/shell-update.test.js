const { test } = require('node:test');
const assert = require('node:assert');
const fs = require('fs');
const os = require('os');
const path = require('path');
const crypto = require('crypto');
const shell = require('../lib/shell-update');
const { checkForShellUpdate, readStagedUpdate } = shell;
const { platformKey } = require('../lib/releases');

function tmp() {
  return fs.mkdtempSync(path.join(os.tmpdir(), 'shell-'));
}
function sha(buf) {
  return crypto.createHash('sha256').update(buf).digest('hex');
}
const MURL = 'http://x/shell-manifest.json';
const DURL = 'http://x/varic.dmg';

// A throwaway signing keypair so fixtures sign without the real private key.
const { publicKey: TEST_PUB, privateKey: TEST_PRIV } = crypto.generateKeyPairSync('ed25519');
const TEST_PUB_PEM = TEST_PUB.export({ type: 'spki', format: 'pem' });

// The platform the checks default to: this machine's. Fixtures sign their file for it.
const HOST = platformKey() || 'macos-arm64';
const sign = (payload) => crypto.sign(null, Buffer.from(payload), TEST_PRIV).toString('base64');

// The lane the app under test was built for; fixtures are published for it unless a test says not.
const LANE = 'uat';

// A manifest as release-ui.mjs writes it: `m`'s url + sha256 as HOST's signed entry, stamped and
// signed for `lane` (plus the pre-lane signatures older apps verify).
function signManifest(m, platforms = [HOST], lane = LANE) {
  m.lane = lane;
  m.sig = sign(shell.signedShellPayload(m));
  m.platforms = {};
  for (const key of platforms) {
    const entry = { url: m.url, sha256: m.sha256 };
    entry.sig = sign(shell.signedPlatformPayload(m, key, entry));
    entry.lane_sig = sign(shell.signedLanePlatformPayload(m, key, entry, lane));
    m.platforms[key] = entry;
  }
  return m;
}
const noDmg = (dir) => !fs.readdirSync(dir).some((f) => f.startsWith('varic-'));

// Serves `manifest` for the manifest url and `dmgBytes` for the dmg url. No network.
function fakeFetch(manifest, dmgBytes) {
  return async (url) => {
    if (url === manifest.url) {
      return { ok: true, arrayBuffer: async () => dmgBytes };
    }
    return { ok: true, json: async () => manifest };
  };
}

test('signedShellPayload is shell_version\\ncontract_version\\nsha256', () => {
  const m = { shell_version: '0.2.0', contract_version: 1, url: DURL, sha256: 'deadbeef' };
  assert.strictEqual(shell.signedShellPayload(m), `${m.shell_version}\n${m.contract_version}\n${m.sha256}`);
});

test('happy path downloads and stages a newer verified shell update', async () => {
  const dir = tmp();
  const buf = Buffer.from('DMGBYTES');
  const manifest = signManifest({ shell_version: '0.2.0', contract_version: 1, url: DURL, sha256: sha(buf) });
  const r = await checkForShellUpdate({ manifestUrl: MURL, currentVersion: '0.1.0', shellContractVersion: 1, cacheDir: dir, fetchFn: fakeFetch(manifest, buf), pubKeyPem: TEST_PUB_PEM, lane: LANE });
  assert.strictEqual(r.updated, true);
  assert.strictEqual(r.version, '0.2.0');
  assert.ok(fs.existsSync(r.dmgPath));
  const staged = readStagedUpdate({ cacheDir: dir });
  assert.ok(staged);
  assert.strictEqual(staged.version, '0.2.0');
  assert.strictEqual(staged.dmgPath, r.dmgPath);
});

test('bad signature is rejected', async () => {
  const dir = tmp();
  const buf = Buffer.from('DMGBYTES');
  const manifest = signManifest({ shell_version: '0.2.0', contract_version: 1, url: DURL, sha256: sha(buf) });
  manifest.platforms[HOST].sha256 = sha(Buffer.from('OTHER'));
  const r = await checkForShellUpdate({ manifestUrl: MURL, currentVersion: '0.1.0', shellContractVersion: 1, cacheDir: dir, fetchFn: fakeFetch(manifest, buf), pubKeyPem: TEST_PUB_PEM, lane: LANE });
  assert.strictEqual(r.updated, false);
  assert.match(r.reason, /bad signature/);
  assert.strictEqual(readStagedUpdate({ cacheDir: dir }), null);
});

test('contract downgrade is rejected', async () => {
  const dir = tmp();
  const buf = Buffer.from('DMGBYTES');
  const manifest = signManifest({ shell_version: '0.2.0', contract_version: 1, url: DURL, sha256: sha(buf) });
  const r = await checkForShellUpdate({ manifestUrl: MURL, currentVersion: '0.1.0', shellContractVersion: 2, cacheDir: dir, fetchFn: fakeFetch(manifest, buf), pubKeyPem: TEST_PUB_PEM, lane: LANE });
  assert.strictEqual(r.updated, false);
  assert.match(r.reason, /contract downgrade/);
  assert.strictEqual(readStagedUpdate({ cacheDir: dir }), null);
});

test('newer contract is accepted (shell carries its own stack)', async () => {
  const dir = tmp();
  const buf = Buffer.from('DMGBYTES');
  const manifest = signManifest({ shell_version: '0.2.0', contract_version: 2, url: DURL, sha256: sha(buf) });
  const r = await checkForShellUpdate({ manifestUrl: MURL, currentVersion: '0.1.0', shellContractVersion: 1, cacheDir: dir, fetchFn: fakeFetch(manifest, buf), pubKeyPem: TEST_PUB_PEM, lane: LANE });
  assert.strictEqual(r.updated, true);
});

test('not-newer version is not downloaded', async () => {
  const dir = tmp();
  const buf = Buffer.from('DMGBYTES');
  const manifest = signManifest({ shell_version: '0.1.0', contract_version: 1, url: DURL, sha256: sha(buf) });
  const r = await checkForShellUpdate({ manifestUrl: MURL, currentVersion: '0.1.0', shellContractVersion: 1, cacheDir: dir, fetchFn: fakeFetch(manifest, buf), pubKeyPem: TEST_PUB_PEM, lane: LANE });
  assert.strictEqual(r.updated, false);
  assert.match(r.reason, /not newer/);
  assert.strictEqual(readStagedUpdate({ cacheDir: dir }), null);
});

test('sha256 mismatch rejects and deletes the dmg', async () => {
  const dir = tmp();
  const buf = Buffer.from('DMGBYTES');
  const manifest = signManifest({ shell_version: '0.2.0', contract_version: 1, url: DURL, sha256: sha(Buffer.from('OTHER')) });
  const r = await checkForShellUpdate({ manifestUrl: MURL, currentVersion: '0.1.0', shellContractVersion: 1, cacheDir: dir, fetchFn: fakeFetch(manifest, buf), pubKeyPem: TEST_PUB_PEM, lane: LANE });
  assert.strictEqual(r.updated, false);
  assert.match(r.reason, /sha256 mismatch/);
  assert.strictEqual(readStagedUpdate({ cacheDir: dir }), null);
  assert.ok(noDmg(dir));
});

test('malformed manifest is rejected (no fail-open)', async () => {
  const dir = tmp();
  const r = await checkForShellUpdate({ manifestUrl: MURL, currentVersion: '0.1.0', shellContractVersion: 1, cacheDir: dir, fetchFn: async () => ({ ok: true, json: async () => ({ nope: true }) }), pubKeyPem: TEST_PUB_PEM, lane: LANE });
  assert.strictEqual(r.updated, false);
  assert.match(r.reason, /invalid manifest/);
});

test('NaN contract_version is rejected', async () => {
  const dir = tmp();
  const manifest = signManifest({ shell_version: '9999.0.0', contract_version: NaN, url: DURL, sha256: 'deadbeef' });
  const r = await checkForShellUpdate({ manifestUrl: MURL, currentVersion: '0.1.0', shellContractVersion: 1, cacheDir: dir, fetchFn: fakeFetch(manifest, Buffer.from('DMGBYTES')), pubKeyPem: TEST_PUB_PEM, lane: LANE });
  assert.strictEqual(r.updated, false);
  assert.strictEqual(readStagedUpdate({ cacheDir: dir }), null);
});

test('manifest fetch network error returns updated:false without throwing', async () => {
  const dir = tmp();
  const r = await checkForShellUpdate({ manifestUrl: MURL, currentVersion: '0.1.0', shellContractVersion: 1, cacheDir: dir, fetchFn: async () => { throw new Error('boom'); }, pubKeyPem: TEST_PUB_PEM, lane: LANE });
  assert.strictEqual(r.updated, false);
  assert.strictEqual(readStagedUpdate({ cacheDir: dir }), null);
});

test('readStagedUpdate returns null on empty cache', () => {
  assert.strictEqual(readStagedUpdate({ cacheDir: tmp() }), null);
});

// FIX 1: an unsigned app stays on the OLD version until the user drag-installs, so
// the version gate keeps re-passing. Without the already-staged short-circuit the
// full (multi-hundred-MB) dmg re-downloads every launch. Assert it's fetched ONCE.
test('does not re-download the dmg on repeated launches with an unchanged manifest', async () => {
  const dir = tmp();
  const buf = Buffer.from('DMGBYTES');
  const manifest = signManifest({ shell_version: '0.2.0', contract_version: 1, url: DURL, sha256: sha(buf) });
  let dmgFetches = 0;
  const countingFetch = async (url) => {
    if (url === manifest.url) {
      dmgFetches++;
      return { ok: true, arrayBuffer: async () => buf };
    }
    return { ok: true, json: async () => manifest };
  };
  const args = { manifestUrl: MURL, currentVersion: '0.1.0', shellContractVersion: 1, cacheDir: dir, fetchFn: countingFetch, pubKeyPem: TEST_PUB_PEM, lane: LANE };
  const r1 = await checkForShellUpdate(args); // first launch: downloads + stages
  assert.strictEqual(r1.updated, true);
  const r2 = await checkForShellUpdate(args); // second launch: already staged
  assert.strictEqual(r2.updated, false);
  assert.match(r2.reason, /already staged/);
  const r3 = await checkForShellUpdate(args); // third launch: still staged
  assert.strictEqual(r3.updated, false);
  assert.match(r3.reason, /already staged/);
  assert.strictEqual(dmgFetches, 1); // the dmg was fetched exactly once
});

// FIX 2a: the staged dmg lives in userData/ (writable by any local process). A
// local attacker who overwrites it AFTER verification but BEFORE the user clicks
// "Install" must not get their bytes surfaced — readStagedUpdate re-hashes.
test('readStagedUpdate rejects a staged dmg whose bytes were overwritten after staging', async () => {
  const dir = tmp();
  const buf = Buffer.from('DMGBYTES');
  const manifest = signManifest({ shell_version: '0.2.0', contract_version: 1, url: DURL, sha256: sha(buf) });
  const r = await checkForShellUpdate({ manifestUrl: MURL, currentVersion: '0.1.0', shellContractVersion: 1, cacheDir: dir, fetchFn: fakeFetch(manifest, buf), pubKeyPem: TEST_PUB_PEM, lane: LANE });
  assert.strictEqual(r.updated, true);
  assert.ok(readStagedUpdate({ cacheDir: dir })); // staged and valid
  fs.writeFileSync(r.dmgPath, 'EVIL-BYTES'); // local tamper after verification
  assert.strictEqual(readStagedUpdate({ cacheDir: dir }), null); // re-hash rejects
  assert.ok(!fs.existsSync(path.join(dir, 'shell-update.json'))); // state dropped
});

// --- checkShellUpdateAvailable: CHECK-ONLY gate decision (no download) -------
test('checkShellUpdateAvailable: available when newer + valid sig', async () => {
  const buf = Buffer.from('DMGBYTES');
  const manifest = signManifest({ shell_version: '0.2.0', contract_version: 1, url: DURL, sha256: sha(buf) });
  const r = await shell.checkShellUpdateAvailable({ manifestUrl: MURL, currentVersion: '0.1.0', shellContractVersion: 1, fetchFn: fakeFetch(manifest, buf), pubKeyPem: TEST_PUB_PEM, lane: LANE });
  assert.strictEqual(r.available, true);
  assert.strictEqual(r.version, '0.2.0');
});

test('checkShellUpdateAvailable: not available when equal version', async () => {
  const buf = Buffer.from('DMGBYTES');
  const manifest = signManifest({ shell_version: '0.1.0', contract_version: 1, url: DURL, sha256: sha(buf) });
  const r = await shell.checkShellUpdateAvailable({ manifestUrl: MURL, currentVersion: '0.1.0', shellContractVersion: 1, fetchFn: fakeFetch(manifest, buf), pubKeyPem: TEST_PUB_PEM, lane: LANE });
  assert.strictEqual(r.available, false);
  assert.match(r.reason, /not newer/);
});

test('checkShellUpdateAvailable: not available when older version', async () => {
  const buf = Buffer.from('DMGBYTES');
  const manifest = signManifest({ shell_version: '0.0.9', contract_version: 1, url: DURL, sha256: sha(buf) });
  const r = await shell.checkShellUpdateAvailable({ manifestUrl: MURL, currentVersion: '0.1.0', shellContractVersion: 1, fetchFn: fakeFetch(manifest, buf), pubKeyPem: TEST_PUB_PEM, lane: LANE });
  assert.strictEqual(r.available, false);
  assert.match(r.reason, /not newer/);
});

test('checkShellUpdateAvailable: bad signature rejected', async () => {
  const buf = Buffer.from('DMGBYTES');
  const manifest = signManifest({ shell_version: '0.2.0', contract_version: 1, url: DURL, sha256: sha(buf) });
  manifest.platforms[HOST].sha256 = sha(Buffer.from('OTHER')); // breaks the signed payload
  const r = await shell.checkShellUpdateAvailable({ manifestUrl: MURL, currentVersion: '0.1.0', shellContractVersion: 1, fetchFn: fakeFetch(manifest, buf), pubKeyPem: TEST_PUB_PEM, lane: LANE });
  assert.strictEqual(r.available, false);
  assert.match(r.reason, /bad signature/);
});

test('checkShellUpdateAvailable: contract downgrade rejected', async () => {
  const buf = Buffer.from('DMGBYTES');
  const manifest = signManifest({ shell_version: '0.2.0', contract_version: 1, url: DURL, sha256: sha(buf) });
  const r = await shell.checkShellUpdateAvailable({ manifestUrl: MURL, currentVersion: '0.1.0', shellContractVersion: 2, fetchFn: fakeFetch(manifest, buf), pubKeyPem: TEST_PUB_PEM, lane: LANE });
  assert.strictEqual(r.available, false);
  assert.match(r.reason, /contract downgrade/);
});

test('checkShellUpdateAvailable: malformed manifest rejected', async () => {
  const r = await shell.checkShellUpdateAvailable({ manifestUrl: MURL, currentVersion: '0.1.0', shellContractVersion: 1, fetchFn: async () => ({ ok: true, json: async () => ({ nope: true }) }), pubKeyPem: TEST_PUB_PEM, lane: LANE });
  assert.strictEqual(r.available, false);
  assert.match(r.reason, /invalid manifest/);
});

// The whole point of the check-only path: it must NOT write to disk and must NOT
// fetch the dmg. fsImpl write methods throw and the dmg url throws if hit.
test('checkShellUpdateAvailable: does NO fs writes and NO dmg download', async () => {
  const buf = Buffer.from('DMGBYTES');
  const manifest = signManifest({ shell_version: '0.2.0', contract_version: 1, url: DURL, sha256: sha(buf) });
  const fsImpl = { ...fs };
  for (const m of ['writeFileSync', 'mkdirSync', 'renameSync', 'rmSync']) {
    fsImpl[m] = () => { throw new Error('NO WRITES'); };
  }
  const fetchFn = async (url) => {
    if (url === manifest.url) throw new Error('NO DMG FETCH');
    return { ok: true, json: async () => manifest };
  };
  const r = await shell.checkShellUpdateAvailable({ manifestUrl: MURL, currentVersion: '0.1.0', shellContractVersion: 1, fetchFn, fsImpl, pubKeyPem: TEST_PUB_PEM, lane: LANE });
  assert.strictEqual(r.available, true);
  assert.strictEqual(r.version, '0.2.0');
});

// FIX 2c: a state file pointing at a dmg OUTSIDE the cache dir (path escape) must
// be rejected, never opened — even if that file happens to exist.
test('readStagedUpdate rejects a dmgPath outside the cache dir', () => {
  const dir = tmp();
  const outside = tmp();
  const evil = path.join(outside, 'evil.dmg');
  fs.writeFileSync(evil, 'EVIL');
  fs.writeFileSync(
    path.join(dir, 'shell-update.json'),
    JSON.stringify({ version: '0.2.0', dmgPath: evil, sha256: sha(Buffer.from('EVIL')) })
  );
  assert.strictEqual(readStagedUpdate({ cacheDir: dir }), null);
  assert.ok(!fs.existsSync(path.join(dir, 'shell-update.json'))); // escape attempt dropped
});

// NICE-TO-HAVE: a VALID sig over the real sha256 but a tampered `url` serving
// DIFFERENT bytes → sha256 mismatch + nothing staged. Proves an unsigned-url swap
// (the url is in the signed payload, but a compromised host could still serve other
// bytes at it) is neutralized by the post-download hash check.
test('valid sig but url serving different bytes is caught by sha256 (no staged state)', async () => {
  const dir = tmp();
  const realBuf = Buffer.from('DMGBYTES');
  const evilBuf = Buffer.from('TOTALLY-DIFFERENT-BYTES');
  // Manifest is honestly signed over sha256(realBuf), but the host serves evilBuf.
  const manifest = signManifest({ shell_version: '0.2.0', contract_version: 1, url: DURL, sha256: sha(realBuf) });
  const r = await checkForShellUpdate({ manifestUrl: MURL, currentVersion: '0.1.0', shellContractVersion: 1, cacheDir: dir, fetchFn: fakeFetch(manifest, evilBuf), pubKeyPem: TEST_PUB_PEM, lane: LANE });
  assert.strictEqual(r.updated, false);
  assert.match(r.reason, /sha256 mismatch/);
  assert.strictEqual(readStagedUpdate({ cacheDir: dir }), null);
  assert.ok(noDmg(dir));
});

// --- per-platform signatures ------------------------------------------------
test('signedPlatformPayload carries the platform key between contract and sha256', () => {
  const m = { shell_version: '0.2.0', contract_version: 1 };
  assert.strictEqual(shell.signedPlatformPayload(m, 'linux-x64', { sha256: 'ab' }), '0.2.0\n1\nlinux-x64\nab');
});

test('each platform verifies its own entry; one platform\'s signature never vouches for another\'s file', () => {
  const m = signManifest({ shell_version: '0.2.0', contract_version: 1, url: DURL, sha256: sha(Buffer.from('aa')) }, ['macos-arm64', 'linux-x64']);
  assert.ok(shell.verifiedPlatformEntry(m, 'macos-arm64', TEST_PUB_PEM, LANE));
  assert.ok(shell.verifiedPlatformEntry(m, 'linux-x64', TEST_PUB_PEM, LANE));
  assert.strictEqual(shell.verifiedPlatformEntry(m, 'windows-x64', TEST_PUB_PEM, LANE), null);
  const swapped = { ...m, platforms: { ...m.platforms, 'linux-x64': { ...m.platforms['macos-arm64'] } } };
  assert.strictEqual(shell.verifiedPlatformEntry(swapped, 'linux-x64', TEST_PUB_PEM, LANE), null);
  const other = crypto.generateKeyPairSync('ed25519').publicKey.export({ type: 'spki', format: 'pem' });
  assert.strictEqual(shell.verifiedPlatformEntry(m, 'macos-arm64', other, LANE), null);
});

test('checkShellUpdateAvailable: a release with no build for this platform is not offered', async () => {
  const buf = Buffer.from('DMGBYTES');
  const m = signManifest({ shell_version: '0.2.0', contract_version: 1, url: DURL, sha256: sha(buf) }, ['macos-arm64']);
  const r = await shell.checkShellUpdateAvailable({ manifestUrl: MURL, currentVersion: '0.1.0', shellContractVersion: 1, platform: 'linux-x64', fetchFn: fakeFetch(m, buf), pubKeyPem: TEST_PUB_PEM, lane: LANE });
  assert.strictEqual(r.available, false);
  assert.match(r.reason, /no linux-x64 build/);
  const none = await shell.checkShellUpdateAvailable({ manifestUrl: MURL, currentVersion: '0.1.0', shellContractVersion: 1, platform: null, fetchFn: fakeFetch(m, buf), pubKeyPem: TEST_PUB_PEM, lane: LANE });
  assert.match(none.reason, /no build for this platform/);
});

test('checkShellUpdateAvailable: a manifest with only the legacy top-level signature is refused', async () => {
  const buf = Buffer.from('DMGBYTES');
  const m = signManifest({ shell_version: '0.2.0', contract_version: 1, url: DURL, sha256: sha(buf) });
  delete m.platforms;
  const r = await shell.checkShellUpdateAvailable({ manifestUrl: MURL, currentVersion: '0.1.0', shellContractVersion: 1, fetchFn: fakeFetch(m, buf), pubKeyPem: TEST_PUB_PEM, lane: LANE });
  assert.strictEqual(r.available, false);
});

test('checkShellUpdateAvailable: a forged version fails the platform signature', async () => {
  const buf = Buffer.from('DMGBYTES');
  const m = signManifest({ shell_version: '0.2.0', contract_version: 1, url: DURL, sha256: sha(buf) });
  m.shell_version = '9.9.9';
  const r = await shell.checkShellUpdateAvailable({ manifestUrl: MURL, currentVersion: '0.1.0', shellContractVersion: 1, fetchFn: fakeFetch(m, buf), pubKeyPem: TEST_PUB_PEM, lane: LANE });
  assert.match(r.reason, /bad signature/);
});

test('checkShellUpdateAvailable: never a version past the server\'s own', async () => {
  const buf = Buffer.from('DMGBYTES');
  const m = signManifest({ shell_version: '0.2.48', contract_version: 1, url: DURL, sha256: sha(buf) });
  const ask = (serverVersion) => shell.checkShellUpdateAvailable({ manifestUrl: MURL, currentVersion: '0.2.40', shellContractVersion: 1, serverVersion, fetchFn: fakeFetch(m, buf), pubKeyPem: TEST_PUB_PEM, lane: LANE });
  assert.match((await ask('0.2.47')).reason, /newer than the server \(0\.2\.47\)/);
  assert.strictEqual((await ask('0.2.48')).available, true);
  assert.strictEqual((await ask('0.3.0-rc.1')).available, true);
  assert.strictEqual((await ask(null)).available, true, 'an unknown server version sets no cap');
});

test('checkForShellUpdate downloads THIS platform\'s file, named for it', async () => {
  const dir = tmp();
  const mac = Buffer.from('MAC');
  const linux = Buffer.from('LINUX');
  const m = { shell_version: '0.2.0', contract_version: 1, url: 'http://x/varic-0.2.0-arm64.dmg', sha256: sha(mac) };
  m.sig = sign(shell.signedShellPayload(m));
  m.lane = LANE;
  const entry = (url, bytes, key) => { const e = { url, sha256: sha(bytes) }; e.lane_sig = sign(shell.signedLanePlatformPayload(m, key, e, LANE)); return e; };
  m.platforms = {
    'macos-arm64': entry(m.url, mac, 'macos-arm64'),
    'linux-x64': entry('http://x/v/0.2.0/varic-0.2.0-x86_64.AppImage', linux, 'linux-x64'),
  };
  const fetched = [];
  const fetchFn = async (url) => {
    fetched.push(url);
    if (url === MURL) return { ok: true, json: async () => m };
    return { ok: true, arrayBuffer: async () => (url.endsWith('.AppImage') ? linux : mac) };
  };
  const r = await checkForShellUpdate({ manifestUrl: MURL, currentVersion: '0.1.0', shellContractVersion: 1, platform: 'linux-x64', cacheDir: dir, fetchFn, pubKeyPem: TEST_PUB_PEM, lane: LANE });
  assert.strictEqual(r.updated, true, r.reason);
  assert.deepStrictEqual(fetched, [MURL, 'http://x/v/0.2.0/varic-0.2.0-x86_64.AppImage']);
  assert.strictEqual(path.basename(r.dmgPath), 'varic-0.2.0-linux-x64.AppImage');
  assert.strictEqual(readStagedUpdate({ cacheDir: dir }).sha256, sha(linux));
});

// --- the lane (R290): an app updates only from manifests published for its own lane --------
test('signedLanePlatformPayload puts the lane first, ahead of the pre-lane payload', () => {
  const m = { shell_version: '0.2.0', contract_version: 1 };
  assert.strictEqual(shell.signedLanePlatformPayload(m, 'linux-x64', { sha256: 'ab' }, 'uat'), 'uat\nshell\n0.2.0\n1\nlinux-x64\nab');
});

test('checkShellUpdateAvailable: another lane\'s manifest, or one with no lane, is refused by name', async () => {
  const buf = Buffer.from('DMGBYTES');
  const ask = (m) => shell.checkShellUpdateAvailable({ manifestUrl: MURL, currentVersion: '0.1.0', shellContractVersion: 1, fetchFn: fakeFetch(m, buf), pubKeyPem: TEST_PUB_PEM, lane: 'uat' });
  const prod = signManifest({ shell_version: '0.2.0', contract_version: 1, url: DURL, sha256: sha(buf) }, [HOST], 'production');
  assert.match((await ask(prod)).reason, /lane mismatch: manifest "production", app uat/);
  const preLane = signManifest({ shell_version: '0.2.0', contract_version: 1, url: DURL, sha256: sha(buf) });
  delete preLane.lane;
  assert.match((await ask(preLane)).reason, /lane mismatch: manifest undefined, app uat/);
  assert.strictEqual((await ask(signManifest({ shell_version: '0.2.0', contract_version: 1, url: DURL, sha256: sha(buf) }))).available, true);
});

test('checkShellUpdateAvailable: a lane stamp rewritten after signing fails the signature', async () => {
  const buf = Buffer.from('DMGBYTES');
  const m = signManifest({ shell_version: '0.2.0', contract_version: 1, url: DURL, sha256: sha(buf) }, [HOST], 'production');
  m.lane = 'uat';
  const r = await shell.checkShellUpdateAvailable({ manifestUrl: MURL, currentVersion: '0.1.0', shellContractVersion: 1, fetchFn: fakeFetch(m, buf), pubKeyPem: TEST_PUB_PEM, lane: 'uat' });
  assert.match(r.reason, /bad signature/);
});

test('checkShellUpdateAvailable: an app with no lane updates from nothing', async () => {
  const buf = Buffer.from('DMGBYTES');
  const m = signManifest({ shell_version: '0.2.0', contract_version: 1, url: DURL, sha256: sha(buf) });
  const r = await shell.checkShellUpdateAvailable({ manifestUrl: MURL, currentVersion: '0.1.0', shellContractVersion: 1, fetchFn: fakeFetch(m, buf), pubKeyPem: TEST_PUB_PEM });
  assert.strictEqual(r.available, false);
  assert.match(r.reason, /lane mismatch/);
});

test('a UI lane signature never verifies as a shell one, and a sha256 must be one', () => {
  const ota = require('../lib/ota');
  const m = signManifest({ shell_version: '0.2.0', contract_version: 1, url: DURL, sha256: sha(Buffer.from('X')) });
  const e = m.platforms[HOST];
  const asUi = { ui_version: m.shell_version, contract_version: m.contract_version, sha256: e.sha256 };
  // The same bytes but for the channel line: a UI signature over them is refused here.
  assert.notStrictEqual(ota.signedLanePayload(asUi, LANE), shell.signedLanePlatformPayload(m, HOST, e, LANE));
  e.lane_sig = sign(ota.signedLanePayload(asUi, LANE));
  assert.strictEqual(shell.verifiedPlatformEntry(m, HOST, TEST_PUB_PEM, LANE), null);
  const bad = signManifest({ shell_version: '0.2.0', contract_version: 1, url: DURL, sha256: 'AA'.repeat(32) });
  assert.strictEqual(shell.verifiedPlatformEntry(bad, HOST, TEST_PUB_PEM, LANE), null);
});

// Electron 45 needs macOS 13 (Darwin 22): a Mac below that is never offered the new shell.
test('checkShellUpdateAvailable: a Mac below macOS 13 is not offered the shell, and nothing is fetched', async () => {
  let fetched = false;
  const fetchFn = async () => { fetched = true; return { ok: false }; };
  for (const osRelease of ['21.6.0', '20.6.0']) {
    const r = await shell.checkShellUpdateAvailable({ manifestUrl: MURL, currentVersion: '0.1.0', shellContractVersion: 1, platform: 'macos-arm64', osRelease, fetchFn, pubKeyPem: TEST_PUB_PEM, lane: LANE });
    assert.deepStrictEqual(r, { available: false, reason: 'needs macOS 13 or later' });
  }
  const d = await checkForShellUpdate({ manifestUrl: MURL, currentVersion: '0.1.0', shellContractVersion: 1, platform: 'macos-x64', osRelease: '21.6.0', cacheDir: tmp(), fetchFn, pubKeyPem: TEST_PUB_PEM, lane: LANE });
  assert.deepStrictEqual(d, { updated: false, reason: 'needs macOS 13 or later' });
  assert.strictEqual(fetched, false);
});

test('checkShellUpdateAvailable: macOS 13 and later, and other systems on any release, are offered it', async () => {
  const buf = Buffer.from('DMGBYTES');
  for (const [platform, osRelease] of [['macos-arm64', '22.1.0'], ['macos-arm64', '25.5.0'], ['linux-x64', '5.15.0'], ['windows-x64', '10.0.19045']]) {
    const m = signManifest({ shell_version: '0.2.0', contract_version: 1, url: DURL, sha256: sha(buf) }, [platform]);
    const r = await shell.checkShellUpdateAvailable({ manifestUrl: MURL, currentVersion: '0.1.0', shellContractVersion: 1, platform, osRelease, fetchFn: fakeFetch(m, buf), pubKeyPem: TEST_PUB_PEM, lane: LANE });
    assert.strictEqual(r.available, true, `${platform} ${osRelease}: ${r.reason}`);
  }
});

test('the packaged Mac app declares macOS 13 as its minimum, and only scripts/notarize.js notarizes it', () => {
  const { mac, afterSign } = require('../package.json').build;
  assert.strictEqual(mac.minimumSystemVersion, '13.0');
  assert.strictEqual(mac.notarize, false);
  assert.strictEqual(afterSign, 'scripts/notarize.js');
});
