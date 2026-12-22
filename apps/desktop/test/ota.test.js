const { test } = require('node:test');
const assert = require('node:assert');
const fs = require('fs');
const os = require('os');
const path = require('path');
const crypto = require('crypto');

const zlib = require('zlib');
const { execFileSync } = require('child_process');

const ota = require('../lib/ota');
const { resolveActiveDist, compareVersions, checkAndDownload, defaultExtractFn } = ota;

// --- Minimal ustar tar writer (no deps) so the SECURITY tests below can craft
// hostile member names (../, absolute, symlink) and run them through the REAL
// defaultExtractFn (system tar). Tar blocks are 512 bytes; ustar magic.
function tarHeader({ name, size = 0, typeflag = '0', linkname = '' }) {
  const h = Buffer.alloc(512, 0);
  const writeStr = (s, off, len) => h.write(s.slice(0, len), off, 'ascii');
  const writeOct = (n, off, len) =>
    h.write(n.toString(8).padStart(len - 1, '0') + '\0', off, 'ascii');
  writeStr(name, 0, 100);
  writeOct(0o644, 100, 8); // mode
  writeOct(0, 108, 8); // uid
  writeOct(0, 116, 8); // gid
  writeOct(size, 124, 12);
  writeOct(Math.floor(Date.now() / 1000), 136, 12);
  writeStr(typeflag, 156, 1);
  writeStr(linkname, 157, 100);
  writeStr('ustar', 257, 6);
  writeStr('00', 263, 2);
  // checksum: spaces while computing, then octal back into field
  h.write('        ', 148, 'ascii');
  let sum = 0;
  for (let i = 0; i < 512; i++) sum += h[i];
  h.write(sum.toString(8).padStart(6, '0') + '\0 ', 148, 'ascii');
  return h;
}

function buildTarGz(entries) {
  const parts = [];
  for (const e of entries) {
    const body = e.body ? Buffer.from(e.body) : Buffer.alloc(0);
    parts.push(tarHeader({ name: e.name, size: body.length, typeflag: e.typeflag, linkname: e.linkname }));
    if (body.length) {
      parts.push(body);
      const pad = (512 - (body.length % 512)) % 512;
      if (pad) parts.push(Buffer.alloc(pad, 0));
    }
  }
  parts.push(Buffer.alloc(1024, 0)); // two zero blocks = EOF
  return zlib.gzipSync(Buffer.concat(parts));
}

function hasSystemTar() {
  try {
    execFileSync('tar', ['--version'], { stdio: 'ignore' });
    return true;
  } catch {
    return false;
  }
}

function tmp() {
  return fs.mkdtempSync(path.join(os.tmpdir(), 'ota-'));
}

function sha(buf) {
  return crypto.createHash('sha256').update(buf).digest('hex');
}

// fetchFn that serves `manifest` for the manifest url and `tarballBytes` for the
// bundle url. No network, no real tar.
function fakeFetch(manifest, tarballBytes) {
  return async (url) => {
    if (url === manifest.url) {
      return { ok: true, arrayBuffer: async () => tarballBytes };
    }
    return { ok: true, json: async () => manifest };
  };
}

// Simulates `tar -xzf` by laying down an index.html in the dest.
function fakeExtract(_tarballPath, destDir) {
  fs.mkdirSync(destDir, { recursive: true });
  fs.writeFileSync(path.join(destDir, 'index.html'), 'hi');
}

// P2: a throwaway signing keypair. Every manifest a test feeds checkAndDownload
// must be signed with TEST_PRIV (signature is now the FIRST trust gate), and the
// call must inject TEST_PUB_PEM so verification uses this test key, not the
// pinned repo key.
const { publicKey: TEST_PUB, privateKey: TEST_PRIV } = crypto.generateKeyPairSync('ed25519');
const TEST_PUB_PEM = TEST_PUB.export({ type: 'spki', format: 'pem' });

// The lane the app under test was built for; fixtures are published for it unless a test says not.
const LANE = 'uat';

function signManifest(m, lane = LANE) {
  m.lane = lane;
  m.sig = crypto.sign(null, Buffer.from(ota.signedPayload(m)), TEST_PRIV).toString('base64');
  m.lane_sig = crypto.sign(null, Buffer.from(ota.signedLanePayload(m, lane)), TEST_PRIV).toString('base64');
  return m;
}

const MURL = 'http://x/manifest.json';
const BURL = 'http://x/bundle.tar.gz';

// STRICT LOCKSTEP (2026-08-04) reshapes these tests. An install now requires
// `ui_version === currentVersion`, so the only reachable install is the stale-pointer repair:
// a cache pointing at an OLD bundle while the shell has moved on. Every test that exercises
// the download/verify/extract machinery therefore seeds such a pointer first.
function seedActive(dir, version) {
  const uiDir = path.join(dir, 'ui', version);
  fs.mkdirSync(uiDir, { recursive: true });
  fs.writeFileSync(path.join(uiDir, 'index.html'), `<html>${version}</html>`);
  fs.writeFileSync(path.join(dir, 'active.json'), JSON.stringify({ version }));
  return uiDir;
}

test('compareVersions orders dotted numeric versions', () => {
  assert.equal(compareVersions('2026.06.22', '2026.06.21'), 1);
  assert.equal(compareVersions('2026.06.21', '2026.06.22'), -1);
  assert.equal(compareVersions('2026.06.22', '2026.06.22'), 0);
  assert.equal(compareVersions('2026.6.2', '2026.06.02'), 0);
});

test('compareVersions orders uat build numbers, and a release above its own builds', () => {
  assert.equal(compareVersions('1.0.1-uat.7', '1.0.1-uat.6'), 1);
  assert.equal(compareVersions('1.0.1-uat.10', '1.0.1-uat.9'), 1);
  assert.equal(compareVersions('1.0.2-uat.1', '1.0.1-uat.9'), 1);
  assert.equal(compareVersions('2.1.0-uat.1', '2.0.1-uat.7'), 1);
  assert.equal(compareVersions('1.0.1', '1.0.1-uat.9'), 1);
  assert.equal(compareVersions('1.0.1-uat.3', '1.0.1-uat.3'), 0);
  assert.equal(compareVersions('1.0.1+5', '1.0.1'), 0);
});

test('resolveActiveDist returns null on empty cache', () => {
  assert.equal(resolveActiveDist({ cacheDir: tmp(), shellVersion: '2026.06.22' }), null);
});

// --- STRICT LOCKSTEP: the UI served must be the shell's own version -----------
// These are the tests that make `app 0.1.84 running UI 0.1.85` unreachable. The
// motivating incident: a 0.1.85 UI bundle installed onto a 0.1.84 shell, same
// contract number, no error — the panel silently ran a two-day-old engine.

test('LOCKSTEP: a UI bundle whose version != the shell version is REFUSED', async () => {
  const dir = tmp();
  const buf = Buffer.from('TARBYTES');
  const manifest = signManifest({ ui_version: '0.1.85', contract_version: 1, url: BURL, sha256: sha(buf) });
  const r = await checkAndDownload({
    manifestUrl: MURL, cacheDir: dir, shellContractVersion: 1, currentVersion: '0.1.84',
    fetchFn: fakeFetch(manifest, buf), extractFn: fakeExtract, pubKeyPem: TEST_PUB_PEM, lane: LANE,
  });
  assert.equal(r.updated, false);
  assert.match(r.reason, /version mismatch: UI 0\.1\.85 != app 0\.1\.84/);
  // And nothing was written — the refusal is before any download.
  assert.ok(!fs.existsSync(path.join(dir, 'ui', '0.1.85')));
});

test('LOCKSTEP: an OLDER UI bundle is refused too (not just newer)', async () => {
  const dir = tmp();
  const buf = Buffer.from('TARBYTES');
  const manifest = signManifest({ ui_version: '0.1.83', contract_version: 1, url: BURL, sha256: sha(buf) });
  const r = await checkAndDownload({
    manifestUrl: MURL, cacheDir: dir, shellContractVersion: 1, currentVersion: '0.1.84',
    fetchFn: fakeFetch(manifest, buf), extractFn: fakeExtract, pubKeyPem: TEST_PUB_PEM, lane: LANE,
  });
  assert.equal(r.updated, false);
  assert.match(r.reason, /version mismatch/);
});

test('LOCKSTEP: an unknown shell version fails CLOSED (no install)', async () => {
  const dir = tmp();
  const buf = Buffer.from('TARBYTES');
  const manifest = signManifest({ ui_version: '0.1.85', contract_version: 1, url: BURL, sha256: sha(buf) });
  const r = await checkAndDownload({
    manifestUrl: MURL, cacheDir: dir, shellContractVersion: 1, currentVersion: '',
    fetchFn: fakeFetch(manifest, buf), extractFn: fakeExtract, pubKeyPem: TEST_PUB_PEM, lane: LANE,
  });
  assert.equal(r.updated, false);
  assert.match(r.reason, /no shell version/);
});

test('LOCKSTEP HEALS AN ALREADY-SKEWED MACHINE: a cached UI != shell version is not served', () => {
  // Exactly the state a 0.1.85 OTA left on a 0.1.84 install under the OLD policy. Serving
  // the baked baseline instead is what makes the UI match the engine again, with no reinstall.
  const dir = tmp();
  seedActive(dir, '0.1.85');
  assert.equal(resolveActiveDist({ cacheDir: dir, shellVersion: '0.1.84' }), null);
});

test('LOCKSTEP: a cached UI that DOES match the shell version is served', () => {
  const dir = tmp();
  const uiDir = seedActive(dir, '0.1.84');
  assert.equal(resolveActiveDist({ cacheDir: dir, shellVersion: '0.1.84' }), uiDir);
});

test('LOCKSTEP: a missing shell version fails closed at serve time too', () => {
  const dir = tmp();
  seedActive(dir, '0.1.84');
  assert.equal(resolveActiveDist({ cacheDir: dir, shellVersion: undefined }), null);
});

test('happy path: a version-matched bundle replaces a STALE pointer', async () => {
  // The reachable install under lockstep: the shell moved to 2026.06.22 (reinstall), but the
  // cache still points at 2026.06.01 and would otherwise serve the OLD UI on the NEW engine.
  const dir = tmp();
  seedActive(dir, '2026.06.01');
  const buf = Buffer.from('TARBYTES');
  const manifest = signManifest({ ui_version: '2026.06.22', contract_version: 1, url: BURL, sha256: sha(buf) });
  const r = await checkAndDownload({
    manifestUrl: MURL, cacheDir: dir, shellContractVersion: 1, currentVersion: '2026.06.22',
    fetchFn: fakeFetch(manifest, buf), extractFn: fakeExtract, pubKeyPem: TEST_PUB_PEM, lane: LANE,
  });
  assert.equal(r.updated, true);
  assert.equal(r.version, '2026.06.22');
  const active = resolveActiveDist({ cacheDir: dir, shellVersion: '2026.06.22' });
  assert.ok(active.endsWith(path.join('ui', '2026.06.22')));
  assert.ok(fs.existsSync(path.join(active, 'index.html')));
});

test('contract gate: newer contract is rejected, baseline kept', async () => {
  const dir = tmp();
  const buf = Buffer.from('TARBYTES');
  const manifest = signManifest({ ui_version: '2026.06.22', contract_version: 2, url: BURL, sha256: sha(buf) });
  const r = await checkAndDownload({
    manifestUrl: MURL, cacheDir: dir, shellContractVersion: 1, currentVersion: '2026.06.01',
    fetchFn: fakeFetch(manifest, buf), extractFn: fakeExtract, pubKeyPem: TEST_PUB_PEM, lane: LANE,
  });
  assert.equal(r.updated, false);
  assert.match(r.reason, /contract too new/);
  assert.equal(resolveActiveDist({ cacheDir: dir }), null);
});

test('contract gate: NaN contract_version is rejected (no fail-open)', async () => {
  const dir = tmp();
  const buf = Buffer.from('TARBYTES');
  // NaN is typeof 'number' and NaN > shell is false — must be rejected as invalid.
  const manifest = signManifest({ ui_version: '9999.1.1', contract_version: NaN, url: BURL, sha256: sha(buf) });
  const r = await checkAndDownload({
    manifestUrl: MURL, cacheDir: dir, shellContractVersion: 1, currentVersion: '2026.06.01',
    fetchFn: fakeFetch(manifest, buf), extractFn: fakeExtract, pubKeyPem: TEST_PUB_PEM, lane: LANE,
  });
  assert.equal(r.updated, false);
  assert.equal(resolveActiveDist({ cacheDir: dir }), null);
});

test('already-at-this-version: the matching bundle is not re-downloaded', async () => {
  // No active pointer => the shell is serving its baked bundle, which IS currentVersion.
  // A fresh install must therefore never fetch a byte-identical bundle.
  const dir = tmp();
  const buf = Buffer.from('TARBYTES');
  const manifest = signManifest({ ui_version: '2026.06.22', contract_version: 1, url: BURL, sha256: sha(buf) });
  const r = await checkAndDownload({
    manifestUrl: MURL, cacheDir: dir, shellContractVersion: 1, currentVersion: '2026.06.22',
    fetchFn: fakeFetch(manifest, buf), extractFn: fakeExtract, pubKeyPem: TEST_PUB_PEM, lane: LANE,
  });
  assert.equal(r.updated, false);
  assert.match(r.reason, /already at this version/);
  assert.equal(resolveActiveDist({ cacheDir: dir, shellVersion: '2026.06.22' }), null);
});

test('sha256 mismatch rejects install and leaves the previous bundle serving', async () => {
  const dir = tmp();
  const stale = seedActive(dir, '2026.06.01');
  const buf = Buffer.from('TARBYTES');
  const manifest = signManifest({ ui_version: '2026.06.22', contract_version: 1, url: BURL, sha256: sha(Buffer.from('OTHER')) });
  const r = await checkAndDownload({
    manifestUrl: MURL, cacheDir: dir, shellContractVersion: 1, currentVersion: '2026.06.22',
    fetchFn: fakeFetch(manifest, buf), extractFn: fakeExtract, pubKeyPem: TEST_PUB_PEM, lane: LANE,
  });
  assert.equal(r.updated, false);
  assert.match(r.reason, /sha256 mismatch/);
  assert.ok(!fs.existsSync(path.join(dir, 'ui', '2026.06.22')));
  // The pointer is untouched — and lockstep still refuses to SERVE it, so the user gets the
  // baked baseline rather than a mismatched bundle.
  assert.ok(fs.existsSync(stale));
  assert.equal(resolveActiveDist({ cacheDir: dir, shellVersion: '2026.06.22' }), null);
});

test('manifest fetch network error returns updated:false without throwing', async () => {
  const dir = tmp();
  const r = await checkAndDownload({
    manifestUrl: MURL, cacheDir: dir, shellContractVersion: 1, currentVersion: '2026.06.01',
    fetchFn: async () => { throw new Error('boom'); }, extractFn: fakeExtract, pubKeyPem: TEST_PUB_PEM, lane: LANE,
  });
  assert.equal(r.updated, false);
  assert.equal(resolveActiveDist({ cacheDir: dir }), null);
});

test('bad json manifest returns updated:false', async () => {
  const dir = tmp();
  const r = await checkAndDownload({
    manifestUrl: MURL, cacheDir: dir, shellContractVersion: 1, currentVersion: '2026.06.01',
    fetchFn: async () => ({ ok: true, json: async () => ({ nope: true }) }), extractFn: fakeExtract, pubKeyPem: TEST_PUB_PEM, lane: LANE,
  });
  assert.equal(r.updated, false);
  assert.match(r.reason, /invalid manifest/);
});

test('failed extract leaves previous active intact (atomicity)', async () => {
  const dir = tmp();
  const stale = seedActive(dir, '2026.06.22');
  // The shell moved to .23, so the .22 pointer is stale and an install is due — but its
  // extract blows up. The pointer must not move, and the old bundle must survive.
  const buf2 = Buffer.from('TARBYTES2');
  const m2 = signManifest({ ui_version: '2026.06.23', contract_version: 1, url: BURL, sha256: sha(buf2) });
  const r = await checkAndDownload({
    manifestUrl: MURL, cacheDir: dir, shellContractVersion: 1, currentVersion: '2026.06.23',
    fetchFn: fakeFetch(m2, buf2), extractFn: () => { throw new Error('boom'); }, pubKeyPem: TEST_PUB_PEM, lane: LANE,
  });
  assert.equal(r.updated, false);
  assert.equal(resolveActiveDist({ cacheDir: dir, shellVersion: '2026.06.22' }), stale);
  assert.ok(fs.existsSync(path.join(stale, 'index.html')));
  assert.ok(!fs.existsSync(path.join(dir, 'ui', '2026.06.23')));
});

test('prune keeps the active version plus the newest two others', async () => {
  // Successive shell upgrades: each reinstall moves currentVersion, so each round's
  // version-matched bundle installs over the now-stale pointer.
  const dir = tmp();
  seedActive(dir, '2026.05.01');
  for (const v of ['2026.06.01', '2026.06.02', '2026.06.03', '2026.06.04']) {
    const buf = Buffer.from('B' + v);
    const m = signManifest({ ui_version: v, contract_version: 1, url: BURL, sha256: sha(buf) });
    const r = await checkAndDownload({
      manifestUrl: MURL, cacheDir: dir, shellContractVersion: 1, currentVersion: v,
      fetchFn: fakeFetch(m, buf), extractFn: fakeExtract, pubKeyPem: TEST_PUB_PEM, lane: LANE,
    });
    assert.equal(r.updated, true, `expected ${v} to install`);
  }
  const left = fs.readdirSync(path.join(dir, 'ui')).sort();
  // active (04) + newest two others (03, 02); 06.01 and the seeded 05.01 pruned.
  assert.deepEqual(left, ['2026.06.02', '2026.06.03', '2026.06.04']);
  assert.ok(resolveActiveDist({ cacheDir: dir, shellVersion: '2026.06.04' }).endsWith('2026.06.04'));
});

// --- SIGNATURE (P2): authenticity is the FIRST trust gate -------------------
// A sha256 only proves tarball==manifest. The Ed25519 signature proves the
// MANIFEST itself is authentic, so a MITM/compromised host can't push code.

test('SIG: a validly signed manifest installs', async () => {
  const dir = tmp();
  seedActive(dir, '2026.06.01');   // stale pointer => an install is reachable under lockstep
  const buf = Buffer.from('TARBYTES');
  const manifest = signManifest({ ui_version: '2026.06.22', contract_version: 1, url: BURL, sha256: sha(buf) });
  const r = await checkAndDownload({ manifestUrl: MURL, cacheDir: dir, shellContractVersion: 1, currentVersion: '2026.06.22', fetchFn: fakeFetch(manifest, buf), extractFn: fakeExtract, pubKeyPem: TEST_PUB_PEM, lane: LANE });
  assert.equal(r.updated, true);
});

test('SIG: tampered sha256 after signing is rejected (bad signature)', async () => {
  const dir = tmp();
  const buf = Buffer.from('TARBYTES');
  const manifest = signManifest({ ui_version: '2026.06.22', contract_version: 1, url: BURL, sha256: sha(buf) });
  manifest.sha256 = sha(Buffer.from('DIFFERENT'));
  const r = await checkAndDownload({ manifestUrl: MURL, cacheDir: dir, shellContractVersion: 1, currentVersion: '2026.06.01', fetchFn: fakeFetch(manifest, buf), extractFn: fakeExtract, pubKeyPem: TEST_PUB_PEM, lane: LANE });
  assert.equal(r.updated, false);
  assert.match(r.reason, /bad signature/);
  assert.equal(resolveActiveDist({ cacheDir: dir }), null);
});

test('SIG: tampered ui_version after signing is rejected', async () => {
  const buf = Buffer.from('TARBYTES');
  const manifest = signManifest({ ui_version: '2026.06.22', contract_version: 1, url: BURL, sha256: sha(buf) });
  manifest.ui_version = '9999.9.9';
  const r = await checkAndDownload({ manifestUrl: MURL, cacheDir: tmp(), shellContractVersion: 1, currentVersion: '2026.06.01', fetchFn: fakeFetch(manifest, buf), extractFn: fakeExtract, pubKeyPem: TEST_PUB_PEM, lane: LANE });
  assert.equal(r.updated, false);
  assert.match(r.reason, /bad signature/);
});

test('SIG: missing sig is rejected', async () => {
  const buf = Buffer.from('TARBYTES');
  const manifest = { ui_version: '2026.06.22', contract_version: 1, url: BURL, sha256: sha(buf), lane: LANE };
  const r = await checkAndDownload({ manifestUrl: MURL, cacheDir: tmp(), shellContractVersion: 1, currentVersion: '2026.06.01', fetchFn: fakeFetch(manifest, buf), extractFn: fakeExtract, pubKeyPem: TEST_PUB_PEM, lane: LANE });
  assert.equal(r.updated, false);
  assert.match(r.reason, /bad signature/);
});

test('SIG: garbage sig string is rejected', async () => {
  const buf = Buffer.from('TARBYTES');
  const manifest = signManifest({ ui_version: '2026.06.22', contract_version: 1, url: BURL, sha256: sha(buf) });
  manifest.lane_sig = 'not-a-real-base64-signature!!';
  const r = await checkAndDownload({ manifestUrl: MURL, cacheDir: tmp(), shellContractVersion: 1, currentVersion: '2026.06.01', fetchFn: fakeFetch(manifest, buf), extractFn: fakeExtract, pubKeyPem: TEST_PUB_PEM, lane: LANE });
  assert.equal(r.updated, false);
  assert.match(r.reason, /bad signature/);
});

test('SIG: a signature from the WRONG key is rejected', async () => {
  const { privateKey: WRONG } = crypto.generateKeyPairSync('ed25519');
  const buf = Buffer.from('TARBYTES');
  const manifest = { ui_version: '2026.06.22', contract_version: 1, url: BURL, sha256: sha(buf), lane: LANE };
  manifest.lane_sig = crypto.sign(null, Buffer.from(ota.signedLanePayload(manifest, LANE)), WRONG).toString('base64');
  const r = await checkAndDownload({ manifestUrl: MURL, cacheDir: tmp(), shellContractVersion: 1, currentVersion: '2026.06.01', fetchFn: fakeFetch(manifest, buf), extractFn: fakeExtract, pubKeyPem: TEST_PUB_PEM, lane: LANE });
  assert.equal(r.updated, false);
  assert.match(r.reason, /bad signature/);
});

test('ROUND-TRIP: signedPayload + verifyManifestSig agree (signer<->verifier)', () => {
  const manifest = { ui_version: '2026.06.22', contract_version: 1, url: BURL, sha256: sha(Buffer.from('x')) };
  manifest.sig = crypto.sign(null, Buffer.from(ota.signedPayload(manifest)), TEST_PRIV).toString('base64');
  assert.equal(ota.verifyManifestSig(manifest, TEST_PUB_PEM), true);
  assert.equal(ota.signedPayload(manifest), `${manifest.ui_version}\n${manifest.contract_version}\n${manifest.sha256}`);
  manifest.sha256 = 'deadbeef';
  assert.equal(ota.verifyManifestSig(manifest, TEST_PUB_PEM), false);
});

// --- SECURITY: extraction confinement -------------------------------------
// OTA ships EXECUTABLE code. The tarball contents are attacker-controlled the
// moment the manifest/host is compromised (sha256 only proves tarball==manifest).
// A hostile member name must NEVER write outside the per-version dest dir.
// These run the REAL defaultExtractFn (system tar). They assert the canary file
// OUTSIDE dest is never created. If a future change swaps the extractor for one
// that follows `..`/symlinks, these fail loudly.

test('SECURITY: tarball with ../ traversal cannot escape the dest dir', { skip: !hasSystemTar() && 'no system tar' }, () => {
  const root = tmp();
  const dest = path.join(root, 'dest');
  const victim = path.join(root, 'victim');
  fs.mkdirSync(dest, { recursive: true });
  fs.mkdirSync(victim, { recursive: true });
  const tgz = path.join(root, 'evil.tar.gz');
  fs.writeFileSync(tgz, buildTarGz([{ name: '../victim/PWNED', body: 'pwn' }]));
  // tar may throw (refuse) or strip the prefix — either is fine. What matters:
  try { defaultExtractFn(tgz, dest); } catch { /* refusal is acceptable */ }
  assert.ok(!fs.existsSync(path.join(victim, 'PWNED')), 'traversal escaped dest');
});

test('SECURITY: tarball with absolute member path cannot escape the dest dir', { skip: !hasSystemTar() && 'no system tar' }, () => {
  const root = tmp();
  const dest = path.join(root, 'dest');
  const victim = path.join(root, 'victim');
  fs.mkdirSync(dest, { recursive: true });
  fs.mkdirSync(victim, { recursive: true });
  const tgz = path.join(root, 'evil.tar.gz');
  fs.writeFileSync(tgz, buildTarGz([{ name: path.join(victim, 'PWNED_ABS'), body: 'pwn' }]));
  try { defaultExtractFn(tgz, dest); } catch { /* refusal is acceptable */ }
  assert.ok(!fs.existsSync(path.join(victim, 'PWNED_ABS')), 'absolute path escaped dest');
});

test('SECURITY: symlink entry cannot be written through to escape the dest dir', { skip: !hasSystemTar() && 'no system tar' }, () => {
  const root = tmp();
  const dest = path.join(root, 'dest');
  const victim = path.join(root, 'victim');
  fs.mkdirSync(dest, { recursive: true });
  fs.mkdirSync(victim, { recursive: true });
  const tgz = path.join(root, 'evil.tar.gz');
  // 'escape' -> victim dir, then write 'escape/PWNED' (would land in victim if followed)
  fs.writeFileSync(tgz, buildTarGz([
    { name: 'escape', typeflag: '2', linkname: victim },
    { name: 'escape/PWNED_SYMLINK', body: 'pwn' },
  ]));
  try { defaultExtractFn(tgz, dest); } catch { /* refusal is acceptable */ }
  assert.ok(!fs.existsSync(path.join(victim, 'PWNED_SYMLINK')), 'symlink write escaped dest');
});

// --- the lane (R290): a UI bundle is taken only from a manifest published for this app's lane ---
test('signedLanePayload puts the lane first, ahead of the pre-lane payload', () => {
  const m = { ui_version: '0.1.0', contract_version: 2, sha256: 'ab' };
  assert.equal(ota.signedLanePayload(m, 'production'), 'production\nui\n0.1.0\n2\nab');
});

test('LANE: another lane\'s manifest, one with no lane, or a rewritten lane is refused', async () => {
  const buf = Buffer.from('TARBYTES');
  const ask = (m) => checkAndDownload({
    manifestUrl: MURL, cacheDir: tmp(), shellContractVersion: 1, currentVersion: '0.1.0',
    fetchFn: fakeFetch(m, buf), extractFn: fakeExtract, pubKeyPem: TEST_PUB_PEM, lane: 'uat',
  });
  const fresh = (lane) => signManifest({ ui_version: '0.1.0', contract_version: 1, url: BURL, sha256: sha(buf) }, lane);
  assert.match((await ask(fresh('production'))).reason, /lane mismatch: manifest "production", app uat/);
  const preLane = fresh('uat');
  delete preLane.lane;
  assert.match((await ask(preLane)).reason, /lane mismatch: manifest undefined, app uat/);
  const rewritten = fresh('production');
  rewritten.lane = 'uat';
  assert.match((await ask(rewritten)).reason, /bad signature/);
});

test('LANE: a shell lane signature never verifies as a UI one; a sha256 must be 64 hex', async () => {
  const shell = require('../lib/shell-update');
  const buf = Buffer.from('TARBYTES');
  const ask = (m) => checkAndDownload({
    manifestUrl: MURL, cacheDir: tmp(), shellContractVersion: 1, currentVersion: '0.1.0',
    fetchFn: fakeFetch(m, buf), extractFn: fakeExtract, pubKeyPem: TEST_PUB_PEM, lane: LANE,
  });
  const m = signManifest({ ui_version: '0.1.0', contract_version: 1, url: BURL, sha256: sha(buf) });
  const asShell = { shell_version: m.ui_version, contract_version: m.contract_version };
  m.lane_sig = crypto.sign(null, Buffer.from(shell.signedLanePlatformPayload(asShell, 'macos-arm64', { sha256: m.sha256 }, LANE)), TEST_PRIV).toString('base64');
  assert.match((await ask(m)).reason, /bad signature/);
  assert.match((await ask(signManifest({ ui_version: '0.1.0', contract_version: 1, url: BURL, sha256: 'xyz' }))).reason, /invalid manifest/);
});
