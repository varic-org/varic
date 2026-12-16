// Shell self-update channel — Electron-free, pure logic with injected deps.
// Downloads + Ed25519-verifies a signed .dmg manifest in the background, records
// the verified download to a state file, and lets main.js PROMPT the user to
// install it (the app is UNSIGNED, so macOS cannot silently apply a shell update
// — we surface a one-click "Install update" that opens the verified .dmg).
//
// This parallels lib/ota.js (the UI bundle channel) exactly: reason-object
// returns, never-throw top-level check, the same pinned pubkey, the same
// canonical-payload discipline, and the shared Ed25519 verify helper.
//
// Contract gate semantics DIFFER from the UI channel: a UI bundle runs against
// the shell's bundled server, so it refuses a contract_version NEWER than
// the shell. A shell update brings its OWN whole stack (server + runner +
// UI), so it RAISES the ceiling — we refuse a contract DOWNGRADE instead (never
// move the user to an older-contract shell) and accept newer contracts.
const fs = require('fs');
const os = require('os');
const path = require('path');
const crypto = require('crypto');
const { verifyManifestSig: verifySig } = require('./signing');
const { compareVersions } = require('./ota');
const { platformKey } = require('./releases');

// Reuse the SAME pinned pubkey as the UI channel — one key, one trust root.
const DEFAULT_PUBKEY_PATH = path.join(__dirname, '..', 'ui-signing-pub.pem');

// SINGLE source of the signed byte layouts for this channel; release-ui.mjs
// imports these exact functions so the signer and verifier can never drift.
//
// The manifest names every platform's file, each signed on its own:
//   { shell_version, contract_version, url, sha256, sig,       <- macos-arm64, for apps that
//     platforms: { '<key>': { url, sha256, sig }, ... } }          predate `platforms`
// An app verifies ITS platform's entry and nothing else. The platform key is in the signed
// bytes, so one platform's signature can never vouch for another platform's file.
function signedShellPayload(manifest) {
  return `${manifest.shell_version}\n${manifest.contract_version}\n${manifest.sha256}`;
}

function signedPlatformPayload(manifest, platform, entry) {
  return `${manifest.shell_version}\n${manifest.contract_version}\n${platform}\n${entry.sha256}`;
}

// THE LANE (R290), as in lib/ota.js: each entry's `lane_sig` signs the manifest's lane as the
// first line and the channel (`shell`) as the second, ahead of the platform payload, so an app
// installs only its own lane's builds and a UI signature never stands in for one.
// `sig` (above) is what apps from before the lane verify; no app of this version reads it.
function signedLanePlatformPayload(manifest, platform, entry, lane) {
  return `${lane}\nshell\n${signedPlatformPayload(manifest, platform, entry)}`;
}

function verifyShellManifestSig(manifest, pubKeyPem) {
  return verifySig(signedShellPayload(manifest), manifest.sig, pubKeyPem);
}

/** This platform's entry ({ url, sha256, lane_sig }) when its signature for `lane` verifies, else null. */
function verifiedPlatformEntry(manifest, platform, pubKeyPem, lane) {
  const entry = platform && manifest.platforms && Object.hasOwn(manifest.platforms, platform) ? manifest.platforms[platform] : null;
  if (!lane || !entry || typeof entry.url !== 'string' || !/^[0-9a-f]{64}$/.test(entry.sha256)) return null;
  return verifySig(signedLanePlatformPayload(manifest, platform, entry, lane), entry.lane_sig, pubKeyPem) ? entry : null;
}

// The shell's Electron (45) runs on macOS 13 or later, Darwin 22: an older Mac keeps the shell it has.
const MIN_DARWIN = 22;
const macTooOld = (platform, osRelease) => String(platform).startsWith('macos-') && parseInt(osRelease, 10) < MIN_DARWIN;

// A version past the server's own is never offered: the app updates only to what its server
// runs. Pre-release suffixes are dropped for the comparison.
const release = (v) => String(v).split(/[-+]/)[0];

function loadPubKey({ pubKeyPem, pubKeyPath = DEFAULT_PUBKEY_PATH, fsImpl = fs }) {
  if (pubKeyPem) return pubKeyPem;
  return fsImpl.readFileSync(pubKeyPath, 'utf8');
}

function sha256File(filePath, fsImpl = fs) {
  return crypto.createHash('sha256').update(fsImpl.readFileSync(filePath)).digest('hex').toLowerCase();
}

// Best-effort delete of the state file. Never throws — used to drop a staged
// update that no longer verifies (tampered dmg or path escape).
function dropStagedState(cacheDir, fsImpl = fs) {
  try {
    fsImpl.rmSync(path.join(cacheDir, 'shell-update.json'), { force: true });
  } catch {
    /* ignore */
  }
}

// Returns a previously downloaded-and-verified update { version, dmgPath, sha256 }
// or null. Never throws. Hardened against local tampering between staging and the
// user's click: (a) the dmgPath MUST resolve inside cacheDir (reject path escape),
// and (b) the on-disk dmg is RE-HASHED against the persisted sha256. On any
// mismatch/escape we drop the state file so a tampered dmg is never surfaced.
function readStagedUpdate({ cacheDir, fsImpl = fs }) {
  try {
    const p = path.join(cacheDir, 'shell-update.json');
    if (!fsImpl.existsSync(p)) return null;
    const obj = JSON.parse(fsImpl.readFileSync(p, 'utf8'));
    if (
      typeof obj.version !== 'string' || !obj.version ||
      typeof obj.dmgPath !== 'string' || !obj.dmgPath ||
      typeof obj.sha256 !== 'string' || !obj.sha256
    ) {
      return null;
    }
    // Path confinement: the staged dmg must live inside the cache dir. A tampered
    // state file pointing elsewhere is dropped, never opened.
    const resolvedCacheDir = path.resolve(cacheDir);
    const resolvedDmg = path.resolve(obj.dmgPath);
    if (resolvedDmg !== resolvedCacheDir && !resolvedDmg.startsWith(resolvedCacheDir + path.sep)) {
      dropStagedState(cacheDir, fsImpl);
      return null;
    }
    if (!fsImpl.existsSync(obj.dmgPath)) return null;
    // Re-verify the bytes on disk against the sha256 we verified at stage time.
    if (sha256File(obj.dmgPath, fsImpl) !== obj.sha256.toLowerCase()) {
      dropStagedState(cacheDir, fsImpl);
      return null;
    }
    return { version: obj.version, dmgPath: obj.dmgPath, sha256: obj.sha256.toLowerCase() };
  } catch {
    /* ignore */
  }
  return null;
}

function writeStagedUpdate(cacheDir, version, dmgPath, sha256, fsImpl) {
  const p = path.join(cacheDir, 'shell-update.json');
  const tmp = p + '.tmp';
  fsImpl.writeFileSync(tmp, JSON.stringify({ version, dmgPath, sha256: sha256.toLowerCase() }));
  fsImpl.renameSync(tmp, p);
}

// CHECK-ONLY gate decision — "is an update offered?" with NO download, NO fs
// writes, NO staged state. Lifted out of checkForShellUpdate so the active path
// (which only surfaces an in-app "Update" button) can ask the question without
// pulling the multi-hundred-MB .dmg. Same gate ORDER as the UI channel:
// signature FIRST, before we trust ANY field. Never throws — returns a reason.
async function checkShellUpdateAvailable({
  manifestUrl,
  currentVersion,
  shellContractVersion,
  serverVersion = null,
  platform = platformKey(),
  pubKeyPath = DEFAULT_PUBKEY_PATH,
  pubKeyPem,
  fsImpl = fs,
  osRelease = os.release(),
  fetchFn,
  lane,
}) {
  if (macTooOld(platform, osRelease)) return { available: false, reason: 'needs macOS 13 or later' };
  try {
    const res = await fetchFn(manifestUrl);
    if (!res || !res.ok) return { available: false, reason: `manifest fetch failed: ${res && res.status}` };

    const manifest = await res.json();
    if (
      typeof manifest.shell_version !== 'string' ||
      // Finite integer only — NaN/Infinity are typeof 'number' but would fail-OPEN
      // the contract gate below, so reject them here.
      !Number.isInteger(manifest.contract_version)
    ) {
      return { available: false, reason: 'invalid manifest' };
    }

    // FIRST trust gate: authenticity of THIS platform's entry, which also signs the version and
    // contract. Reject before we trust ANY field.
    // Another lane's manifest (or one from before the lane) is refused by name; the platform
    // signature binds the lane, so this only says why early.
    if (!lane || manifest.lane !== lane) {
      return { available: false, reason: `lane mismatch: manifest ${JSON.stringify(manifest.lane)}, app ${lane}` };
    }
    if (!platform) return { available: false, reason: 'no build for this platform' };
    if (!manifest.platforms || !Object.hasOwn(manifest.platforms, platform)) {
      return { available: false, reason: `no ${platform} build in this release` };
    }
    const pubKey = loadPubKey({ pubKeyPem, pubKeyPath, fsImpl });
    const entry = verifiedPlatformEntry(manifest, platform, pubKey, lane);
    if (!entry) return { available: false, reason: 'bad signature' };

    // Contract gate (shell semantics): refuse a DOWNGRADE — never move to an
    // older-contract shell. A newer contract is fine; the shell carries its stack.
    if (manifest.contract_version < shellContractVersion) {
      return { available: false, reason: 'contract downgrade' };
    }

    // Version gate: offer only if strictly newer than the running shell.
    if (compareVersions(manifest.shell_version, currentVersion || '0') <= 0) {
      return { available: false, reason: 'not newer' };
    }
    if (serverVersion && compareVersions(release(manifest.shell_version), release(serverVersion)) > 0) {
      return { available: false, reason: `newer than the server (${serverVersion})` };
    }

    return { available: true, version: manifest.shell_version, manifest, platform, entry };
  } catch (e) {
    return { available: false, reason: e && e.message ? e.message : 'unknown error' };
  }
}

// Fetch+parse the manifest, run the gate (via checkShellUpdateAvailable), then
// download the .dmg → verify sha256 → record it as staged. On ANY failure: no
// staged update, no throw, returns a reason. DORMANT in the active path (we now
// surface a redirect-to-download button instead) but kept + tested as the
// verified in-app-download path for the future.
async function checkForShellUpdate({
  manifestUrl,
  currentVersion,
  shellContractVersion,
  serverVersion = null,
  platform = platformKey(),
  pubKeyPath = DEFAULT_PUBKEY_PATH,
  pubKeyPem,
  cacheDir,
  fsImpl = fs,
  osRelease = os.release(),
  fetchFn,
  lane,
}) {
  const gate = await checkShellUpdateAvailable({
    manifestUrl, currentVersion, shellContractVersion, serverVersion, platform, pubKeyPath, pubKeyPem, fsImpl, osRelease, fetchFn, lane,
  });
  if (!gate.available) return { updated: false, reason: gate.reason };
  const { manifest, entry } = gate;

  try {
    // Already-staged short-circuit: an unsigned app stays on the OLD running
    // version until the user drag-installs, so the version gate above keeps
    // re-passing every launch. Without this we'd re-download the full multi-hundred-
    // MB dmg every time. If a verified staged update already covers this manifest
    // version, stop BEFORE fetching bytes. readStagedUpdate is local-only and
    // re-hash-confirmed, so it never lets a tampered dmg satisfy this gate.
    const staged = readStagedUpdate({ cacheDir, fsImpl });
    if (staged && compareVersions(staged.version, manifest.shell_version) >= 0) {
      return { updated: false, reason: 'already staged' };
    }

    fsImpl.mkdirSync(cacheDir, { recursive: true });
    const ext = path.extname(new URL(entry.url).pathname).replace(/[^.\w]/g, '');
    const dmgPath = path.join(cacheDir, `varic-${manifest.shell_version}-${gate.platform}${ext}`);
    const dl = await fetchFn(entry.url);
    if (!dl || !dl.ok) return { updated: false, reason: `dmg fetch failed: ${dl && dl.status}` };
    fsImpl.writeFileSync(dmgPath, Buffer.from(await dl.arrayBuffer()));

    const actual = sha256File(dmgPath, fsImpl);
    if (actual !== entry.sha256.toLowerCase()) {
      try {
        fsImpl.rmSync(dmgPath, { force: true });
      } catch {
        /* ignore */
      }
      return { updated: false, reason: 'sha256 mismatch' };
    }

    writeStagedUpdate(cacheDir, manifest.shell_version, dmgPath, entry.sha256, fsImpl);
    return { updated: true, version: manifest.shell_version, dmgPath, manifest };
  } catch (e) {
    return { updated: false, reason: e && e.message ? e.message : 'unknown error' };
  }
}

module.exports = {
  checkShellUpdateAvailable,
  checkForShellUpdate,
  readStagedUpdate,
  signedShellPayload,
  signedPlatformPayload,
  signedLanePlatformPayload,
  verifyShellManifestSig,
  verifiedPlatformEntry,
  sha256File,
  DEFAULT_PUBKEY_PATH,
};
