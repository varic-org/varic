// OTA web-UI bundle updates — Electron-free, pure logic with injected deps.
// Manages which frontend/dist directory the backend serves.
//
// POLICY: STRICT LOCKSTEP (2026-08-04). A UI bundle is installed only if its
// ui_version EQUALS the running shell's version. UI and shell move together or
// not at all, so `app 0.1.84 running UI 0.1.85` is unreachable by construction.
//
// WHY the contract_version gate was not enough. It still runs (below, as
// defence-in-depth), but it only catches DECLARED incompatibility — someone has to
// remember to bump three constants. The failure that motivated this rule declared
// nothing: a UI shipped that read a response field an older bundled server
// never emitted. Same contract number, no error, no crash — just a panel quietly
// showing stale behaviour, which cost two days of debugging a "product bug" that
// was really a version skew. Nobody has to remember an equality check.
//
// CONSEQUENCE, accepted deliberately: this channel now installs nothing, because a
// matching version is by definition already installed. Shipping a UI change means
// shipping a .dmg, and shell-update.js's reinstall prompt is the delivery path.
// `release.sh` therefore has no `ui` mode — publishing a UI bundle alone would
// produce a manifest every installed app correctly refuses.
//
// cacheDir layout:
//   <cacheDir>/active.json   -> { "version": "2026.06.22" }  (atomic pointer)
//   <cacheDir>/ui/<version>/ -> extracted bundle (index.html, assets, ...)
//   <cacheDir>/tmp/          -> download + extract staging (never served)
//
// All fs goes through an injected fsImpl so tests need no real disk semantics;
// fetch and the tar extractor are injected too, so tests need no network/tar.
const fs = require('fs');
const path = require('path');
const crypto = require('crypto');
const { verifyManifestSig: verifySig } = require('./signing');

// --- Authenticity (P2): Ed25519 signature over the manifest -----------------
// The sha256 only proves the tarball matches the manifest. It does NOT prove the
// manifest is authentic — a MITM or compromised host can serve a manifest whose
// sha256 matches a malicious tarball. So we sign a canonical payload of the
// fields that matter with a release private key and pin the public key in the
// repo. signedPayload() is the SINGLE source of the byte layout: the release
// signer (scripts/release-ui.mjs) imports this exact function so the two sides
// can never drift.
const DEFAULT_PUBKEY_PATH = path.join(__dirname, '..', 'ui-signing-pub.pem');

function signedPayload(manifest) {
  return `${manifest.ui_version}\n${manifest.contract_version}\n${manifest.sha256}`;
}

function verifyManifestSig(manifest, pubKeyPem) {
  // Delegate the raw Ed25519 verify to the shared helper so the UI and shell
  // channels can never drift to different verify semantics. This channel owns
  // ONLY its canonical signed-payload byte layout (signedPayload above).
  return verifySig(signedPayload(manifest), manifest.sig, pubKeyPem);
}

function loadPubKey({ pubKeyPem, pubKeyPath = DEFAULT_PUBKEY_PATH, fsImpl = fs }) {
  if (pubKeyPem) return pubKeyPem;
  return fsImpl.readFileSync(pubKeyPath, 'utf8');
}

// Returns the active cached bundle dir if one is installed AND valid AND version-matched,
// else null (null => the caller leaves VARIC_FRONTEND_DIST unset and the server
// serves its bundled baseline). Never throws.
//
// LOCKSTEP ENFORCEMENT AT SERVE TIME, which is what actually makes the guarantee true. The
// download gate can only govern future installs; this governs what a user sees RIGHT NOW,
// including a machine already skewed by an install made under the old policy. A cached
// bundle whose version is not the shell's is ignored in favour of the baked baseline, so
// the served UI always matches the engine behind it. Fail-closed on purpose: an absent or
// unreadable `shellVersion` also falls back to the baseline rather than trusting the cache.
function resolveActiveDist({ cacheDir, shellVersion, fsImpl = fs }) {
  try {
    const version = readActiveVersion(cacheDir, fsImpl);
    if (!version) return null;
    if (!shellVersion || version !== shellVersion) return null;
    const dir = path.join(cacheDir, 'ui', version);
    return fsImpl.existsSync(dir) ? dir : null;
  } catch {
    return null;
  }
}

function readActiveVersion(cacheDir, fsImpl) {
  const p = path.join(cacheDir, 'active.json');
  if (!fsImpl.existsSync(p)) return null;
  try {
    const v = JSON.parse(fsImpl.readFileSync(p, 'utf8')).version;
    return typeof v === 'string' && v ? v : null;
  } catch {
    return null;
  }
}

// Dotted numeric compare ('2026.06.22'). Missing segments treated as 0.
function compareVersions(a, b) {
  const as = String(a).split('.');
  const bs = String(b).split('.');
  for (let i = 0; i < Math.max(as.length, bs.length); i++) {
    const x = Number(as[i] || 0);
    const y = Number(bs[i] || 0);
    if (x !== y) return x > y ? 1 : -1;
  }
  return 0;
}

function sha256File(filePath, fsImpl = fs) {
  return crypto.createHash('sha256').update(fsImpl.readFileSync(filePath)).digest('hex').toLowerCase();
}

function writeActive(cacheDir, version, fsImpl) {
  const p = path.join(cacheDir, 'active.json');
  const tmp = p + '.tmp';
  fsImpl.writeFileSync(tmp, JSON.stringify({ version }));
  fsImpl.renameSync(tmp, p);
}

// Keep the active version + the newest `keep` others; remove the rest. Guarded
// by the caller so a prune failure never fails an otherwise-good install.
function pruneOld(cacheDir, activeVersion, keep, fsImpl) {
  const uiDir = path.join(cacheDir, 'ui');
  const versions = fsImpl
    .readdirSync(uiDir)
    .filter((d) => d !== activeVersion)
    .sort((a, b) => compareVersions(b, a));
  for (const v of versions.slice(keep)) {
    fsImpl.rmSync(path.join(uiDir, v), { recursive: true, force: true });
  }
}

// Fetch+parse the manifest, gate on contract + staleness, then download →
// verify sha256 → extract to temp → atomically rename into ui/<version>/ →
// flip active.json. On ANY failure: no change, no throw, active pointer intact.
async function checkAndDownload({
  manifestUrl,
  cacheDir,
  shellContractVersion,
  currentVersion,
  fetchFn,
  extractFn = defaultExtractFn,
  fsImpl = fs,
  pubKeyPem,
  pubKeyPath = DEFAULT_PUBKEY_PATH,
}) {
  let tarballPath = null;
  let extractDir = null;
  try {
    const res = await fetchFn(manifestUrl);
    if (!res || !res.ok) return { updated: false, reason: `manifest fetch failed: ${res && res.status}` };

    const manifest = await res.json();
    if (
      typeof manifest.ui_version !== 'string' ||
      // Must be a finite integer — NaN/Infinity are typeof 'number' but would
      // fail-OPEN the contract gate below (NaN > x is false), so reject them here.
      !Number.isInteger(manifest.contract_version) ||
      typeof manifest.url !== 'string' ||
      typeof manifest.sha256 !== 'string'
    ) {
      return { updated: false, reason: 'invalid manifest' };
    }

    // FIRST trust gate: authenticity. Reject before we trust ANY field (url,
    // contract, sha) — an unsigned/forged manifest controls all of them.
    const pubKey = loadPubKey({ pubKeyPem, pubKeyPath, fsImpl });
    if (!verifyManifestSig(manifest, pubKey)) {
      return { updated: false, reason: 'bad signature' };
    }

    if (manifest.contract_version > shellContractVersion) {
      return { updated: false, reason: `contract too new: ${manifest.contract_version} > ${shellContractVersion}` };
    }

    // STRICT LOCKSTEP. The UI bundle must be the EXACT version of the shell running
    // it. See the header for why the contract gate above was not enough: it only
    // catches DECLARED incompatibility, and a UI that reads a field a older
    // server never emits is not a contract change — it is a silent wrong answer.
    // Refusing on version inequality needs no one to remember anything.
    //
    // The consequence is deliberate: there is never a "newer" UI to fetch, so this
    // channel installs nothing and shell-update.js's reinstall prompt is the only path
    // forward. A stray or replayed manifest therefore cannot move any installed app.
    if (!currentVersion) {
      return { updated: false, reason: 'no shell version to match against' };
    }
    if (manifest.ui_version !== currentVersion) {
      return {
        updated: false,
        reason: `version mismatch: UI ${manifest.ui_version} != app ${currentVersion}`
          + ` — reinstall the app to move to ${manifest.ui_version}`,
      };
    }
    // The version matches the shell. Install only if we are not ALREADY serving it — where
    // "already" includes the bundle baked into the shell, so a fresh install never re-downloads
    // a byte-identical bundle.
    //
    // The reachable case this exists for is the MIRROR-IMAGE skew: a user on shell 0.1.84 with
    // an active pointer at 0.1.84 reinstalls shell 0.1.85. The pointer now overrides the newer
    // baked bundle and serves the OLD UI on the NEW engine — the same class of silent mismatch,
    // pointing the other way. Re-installing the matching bundle retires the stale pointer.
    const active = readActiveVersion(cacheDir, fsImpl);
    const serving = active || currentVersion;
    if (manifest.ui_version === serving) {
      return { updated: false, reason: 'already at this version' };
    }

    const stamp = `${Date.now()}-${crypto.randomBytes(4).toString('hex')}`;
    const tmpRoot = path.join(cacheDir, 'tmp');
    fsImpl.mkdirSync(tmpRoot, { recursive: true });
    tarballPath = path.join(tmpRoot, `${stamp}.tar.gz`);

    const dl = await fetchFn(manifest.url);
    if (!dl || !dl.ok) return { updated: false, reason: `bundle fetch failed: ${dl && dl.status}` };
    fsImpl.writeFileSync(tarballPath, Buffer.from(await dl.arrayBuffer()));

    const actual = sha256File(tarballPath, fsImpl);
    if (actual !== manifest.sha256.toLowerCase()) {
      return { updated: false, reason: 'sha256 mismatch' };
    }

    extractDir = path.join(tmpRoot, stamp);
    fsImpl.mkdirSync(extractDir, { recursive: true });
    await extractFn(tarballPath, extractDir, fsImpl);

    // Atomic install: rename the staged dir into place. Only AFTER the new dir
    // exists do we flip active.json — a failure above leaves the old one intact.
    const final = path.join(cacheDir, 'ui', manifest.ui_version);
    fsImpl.mkdirSync(path.join(cacheDir, 'ui'), { recursive: true });
    if (fsImpl.existsSync(final)) fsImpl.rmSync(final, { recursive: true, force: true });
    fsImpl.renameSync(extractDir, final);
    extractDir = null;

    writeActive(cacheDir, manifest.ui_version, fsImpl);

    try {
      pruneOld(cacheDir, manifest.ui_version, 2, fsImpl);
    } catch {
      /* prune is best-effort; a failure must not fail the install */
    }

    return { updated: true, version: manifest.ui_version, reason: 'installed' };
  } catch (e) {
    return { updated: false, reason: e && e.message ? e.message : 'unknown error' };
  } finally {
    cleanup(tarballPath, extractDir, fsImpl);
  }
}

function cleanup(tarballPath, extractDir, fsImpl) {
  try {
    if (tarballPath && fsImpl.existsSync(tarballPath)) fsImpl.rmSync(tarballPath, { force: true });
  } catch {
    /* ignore */
  }
  try {
    if (extractDir && fsImpl.existsSync(extractDir)) fsImpl.rmSync(extractDir, { recursive: true, force: true });
  } catch {
    /* ignore */
  }
}

// Default extractor: system tar (macOS / Linux / Win10+). Dependency-light —
// no node tar package. destDir is created by the caller.
function defaultExtractFn(tarballPath, destDir) {
  require('child_process').execFileSync('tar', ['-xzf', tarballPath, '-C', destDir]);
}

module.exports = {
  resolveActiveDist,
  checkAndDownload,
  compareVersions,
  sha256File,
  defaultExtractFn,
  signedPayload,
  verifyManifestSig,
  DEFAULT_PUBKEY_PATH,
};
