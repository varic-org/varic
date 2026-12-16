// Signs the bundled runtimes' Mach-O files in parallel, before electron-builder signs the app.
// @electron/osx-sign runs `codesign --timestamp` one file at a time on everything isbinaryfile
// flags (~2,000 data files under py-runtime alone), each an Apple timestamp round-trip: that was
// most of a 30-minute signing phase. package.json's build.mac.signIgnore hands these dirs to us.
// Same args osx-sign would use (identity, hardened runtime, timestamp, entitlementsInherit).
const fs = require('fs');
const path = require('path');
const { execFile } = require('child_process');

const RUNTIME_DIRS = ['py-runtime', 'pw-browsers', 'claude-cli', 'pi-cli', 'mise'];
const THIN = new Set([0xfeedface, 0xfeedfacf, 0xcefaedfe, 0xcffaedfe]);
const FAT = new Set([0xcafebabe, 0xcafebabf]);

function isMachO(file) {
  const b = Buffer.alloc(8);
  const fd = fs.openSync(file, 'r');
  let n;
  try { n = fs.readSync(fd, b, 0, 8, 0); } finally { fs.closeSync(fd); }
  if (n < 8) return false;
  const magic = b.readUInt32BE(0);
  if (THIN.has(magic)) return true;
  // 0xcafebabe is also a Java class; there the next word is the class version (>= 45).
  if (FAT.has(magic)) { const archs = b.readUInt32BE(4); return archs > 0 && archs < 20; }
  return false;
}

function walk(dir, out) {
  for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
    const p = path.join(dir, e.name);
    if (e.isDirectory()) walk(p, out);
    else if (e.isFile() && isMachO(p)) out.push(p);
  }
  return out;
}

function findMachO(resourcesDir) {
  const files = [];
  for (const d of RUNTIME_DIRS) {
    const root = path.join(resourcesDir, d);
    if (fs.existsSync(root)) walk(root, files);
  }
  const depth = (f) => f.split(path.sep).length;
  return files.sort((a, b) => depth(b) - depth(a));
}

// electron-builder's own lookup (CSC_NAME, CSC_IDENTITY_AUTO_DISCOVERY, the CSC_LINK keychain it
// imports), so we sign exactly when and as it will.
async function resolveIdentity(packager, deps = {}) {
  const macCodeSign = deps.findIdentity ? null : require('app-builder-lib/out/codeSign/macCodeSign');
  const findIdentity = deps.findIdentity || macCodeSign.findIdentity;
  const isSignAllowed = deps.isSignAllowed || macCodeSign.isSignAllowed;
  const qualifier = packager.platformSpecificBuildOptions.identity;
  if (qualifier === null || !isSignAllowed(false)) return null;
  const { keychainFile } = await packager.codeSigningInfo.value;
  const id = (await findIdentity('Developer ID Application', qualifier, keychainFile))
    || (await findIdentity('Mac Developer', qualifier, keychainFile));
  return id ? { identity: id.hash || id.name, keychain: keychainFile } : null;
}

function codesign(args) {
  return new Promise((resolve, reject) => {
    execFile('/usr/bin/codesign', args, (err, _out, stderr) => (err ? reject(new Error(stderr.trim() || err.message)) : resolve()));
  });
}

async function signAll(files, { identity, keychain, entitlements, jobs, run = codesign, retries = 3, backoffMs = 2000 }) {
  const base = ['--sign', identity, '--force', '--timestamp', '--options', 'runtime', '--entitlements', entitlements];
  if (keychain) base.push('--keychain', keychain);
  let next = 0;
  let failed = false;
  const signOne = async (file) => {
    for (let attempt = 1; ; attempt++) {
      try { return await run([...base, file]); } catch (e) {
        if (attempt >= retries) throw new Error(`presign-mac: codesign failed ${retries}x on ${file}: ${e.message}`);
        await new Promise((r) => setTimeout(r, backoffMs * attempt));
      }
    }
  };
  const worker = async () => {
    while (!failed && next < files.length) {
      const file = files[next++];
      try { await signOne(file); } catch (e) { failed = true; throw e; }
    }
  };
  await Promise.all(Array.from({ length: Math.min(jobs, files.length) }, worker));
}

async function presignMac(context, deps = {}) {
  if (context.electronPlatformName !== 'darwin') return;
  const log = deps.log || console.log;
  const { packager } = context;
  const signer = await resolveIdentity(packager, deps);
  if (!signer) { log('presign-mac: no signing identity, skipped (electron-builder will not sign either)'); return; }
  const app = path.join(context.appOutDir, `${packager.appInfo.productFilename}.app`);
  const files = findMachO(path.join(app, 'Contents', 'Resources'));
  // A bad value (0, -1, 0.5) would start no worker and sign nothing: at least one.
  const jobs = Math.max(1, Math.floor(Number(process.env.VARIC_PRESIGN_JOBS) || 8));
  const inherit = packager.platformSpecificBuildOptions.entitlementsInherit;
  if (!inherit) throw new Error('presign-mac: build.mac.entitlementsInherit is unset; it signs the runtimes');
  const entitlements = path.resolve(packager.projectDir, inherit);
  const t0 = Date.now();
  await signAll(files, { ...signer, entitlements, jobs, run: deps.run });
  log(`presign-mac: ${files.length} Mach-O signed in ${((Date.now() - t0) / 1000).toFixed(1)}s with ${jobs} jobs`);
}

module.exports = { isMachO, findMachO, resolveIdentity, signAll, presignMac };
