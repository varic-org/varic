// macOS: install a downloaded, verified shell update (.dmg) over the running app and reopen it.
// Electron-free; every side effect is injected. `execFile` is child_process.execFile promisified.
//
// The app is Developer-ID signed and notarized, so the new bundle is checked the way macOS
// would: same CFBundleIdentifier as the running one (R736 — a legacy install offered another
// bundle id is never overwritten), a valid deep signature, the same signing team. It is copied
// next to the running bundle (same volume, so the final rename is atomic); the swap itself runs
// in a detached helper AFTER this process exits, because quitting stops the bundled backend
// that runs out of the bundle. Anything short of a staged copy returns { ok: false, reason }
// and the caller falls back to opening the disk image.
const fs = require('fs');
const os = require('os');
const path = require('path');
const crypto = require('crypto');

const HDIUTIL = '/usr/bin/hdiutil';
const CODESIGN = '/usr/bin/codesign';
const PLUTIL = '/usr/bin/plutil';
const DITTO = '/usr/bin/ditto';
const OPEN = '/usr/bin/open';
const SLOW = { timeout: 180000 };

// $1 pid to wait for, $2 staged bundle, $3 target bundle, $4 the `open` to run.
const SWAP_SCRIPT = `pid=$1 stage=$2 target=$3 open=$4
i=0
while kill -0 "$pid" 2>/dev/null; do
  i=$((i+1))
  if [ "$i" -gt 600 ]; then rm -rf "$stage"; exit 1; fi
  sleep 0.5
done
old="$target.old-$$"
if ! mv "$target" "$old"; then rm -rf "$stage"; "$open" "$target"; exit 1; fi
if ! mv "$stage" "$target"; then mv "$old" "$target" || target="$old"; rm -rf "$stage"; "$open" "$target"; exit 1; fi
/usr/bin/xattr -dr com.apple.quarantine "$target" 2>/dev/null
"$open" "$target"
rm -rf "$old"
`;

function bundlePathFrom(execPath) {
  const m = /^(.+\.app)\/Contents\/MacOS\/[^/]+$/.exec(execPath || '');
  return m ? m[1] : null;
}

async function bundleId(execFile, app) {
  const { stdout } = await execFile(PLUTIL, ['-extract', 'CFBundleIdentifier', 'raw', '-o', '-', path.join(app, 'Contents', 'Info.plist')]);
  return String(stdout).trim();
}

// codesign -dv prints to stderr; an ad-hoc or unsigned bundle says "TeamIdentifier=not set".
async function teamId(execFile, app) {
  const { stderr } = await execFile(CODESIGN, ['-dv', '--verbose=2', app], SLOW);
  const m = /^TeamIdentifier=(.+)$/m.exec(String(stderr));
  return m && m[1].trim() !== 'not set' ? m[1].trim() : null;
}

async function detach(execFile, mp) {
  try { await execFile(HDIUTIL, ['detach', mp], SLOW); } catch {
    try { await execFile(HDIUTIL, ['detach', mp, '-force'], SLOW); } catch { /* left mounted; harmless */ }
  }
}

const MOUNT_PREFIX = 'varic-update-';

// What an earlier press left behind when the app quit or crashed mid-way: staged and old
// copies beside the bundle, and mounts of this disk image (ours, or the one an earlier
// fallback opened for the user) — a mounted image refuses a second attach ("Resource busy").
async function sweep({ dmg, bundle, execFile, fsImpl }) {
  const parent = path.dirname(bundle);
  const name = path.basename(bundle);
  for (const n of fsImpl.readdirSync(parent)) {
    if (n.startsWith(`.${name}.update-`) || n.startsWith(`${name}.old-`)) fsImpl.rmSync(path.join(parent, n), { recursive: true, force: true });
  }
  const real = (p) => { try { return fsImpl.realpathSync(p); } catch { return p; } };
  const images = new Set([dmg, real(dmg)]);
  const prefixes = [path.join(os.tmpdir(), MOUNT_PREFIX), path.join(real(os.tmpdir()), MOUNT_PREFIX)];
  const plist = path.join(os.tmpdir(), `${MOUNT_PREFIX}info-${crypto.randomBytes(4).toString('hex')}.plist`);
  let info;
  try {
    const { stdout } = await execFile(HDIUTIL, ['info', '-plist'], SLOW);
    fsImpl.writeFileSync(plist, stdout);
    info = JSON.parse((await execFile(PLUTIL, ['-convert', 'json', '-o', '-', plist])).stdout);
  } finally {
    fsImpl.rmSync(plist, { force: true });
  }
  for (const img of info.images || []) {
    const mounts = (img['system-entities'] || []).map((e) => e['mount-point']).filter(Boolean);
    const ours = mounts.filter((m) => prefixes.some((p) => m.startsWith(p)));
    if (!images.has(img['image-path']) && !ours.length) continue;
    for (const m of mounts) await detach(execFile, m);
    for (const m of ours) { try { fsImpl.rmdirSync(m); } catch { /* still mounted */ } }
  }
}

// Attach, check, copy the new bundle next to the running one; returns the staged path.
async function stageFrom({ dmg, bundle, execFile, fsImpl }) {
  const mp = fsImpl.mkdtempSync(path.join(os.tmpdir(), MOUNT_PREFIX));
  let stage = null;
  try {
    await execFile(HDIUTIL, ['attach', '-nobrowse', '-noautoopen', '-readonly', '-mountpoint', mp, dmg], SLOW);
    const id = await bundleId(execFile, bundle);
    let found = null;
    for (const name of fsImpl.readdirSync(mp).filter((n) => n.endsWith('.app'))) {
      const app = path.join(mp, name);
      if ((await bundleId(execFile, app).catch(() => null)) === id) { found = app; break; }
    }
    if (!found) throw new Error(`the disk image holds no app with bundle id ${id}`);
    stage = path.join(path.dirname(bundle), `.${path.basename(bundle)}.update-${crypto.randomBytes(4).toString('hex')}`);
    await execFile(DITTO, [found, stage], SLOW);
    // Checked after the copy, so what is verified is exactly what gets installed.
    await execFile(CODESIGN, ['--verify', '--deep', '--strict', stage], SLOW);
    const [mine, theirs] = [await teamId(execFile, bundle), await teamId(execFile, stage)];
    if (!mine || !theirs || mine !== theirs) throw new Error(`signing team differs (running ${mine || 'none'}, update ${theirs || 'none'})`);
    return stage;
  } catch (e) {
    if (stage) fsImpl.rmSync(stage, { recursive: true, force: true });
    throw e;
  } finally {
    await detach(execFile, mp);
    try { fsImpl.rmdirSync(mp); } catch { /* still mounted */ }
  }
}

async function installInPlace({ dmg, packaged, execPath, pid, execFile, spawn, quit, log = () => {}, onStart = () => {}, fsImpl = fs, openBin = OPEN }) {
  const fail = (reason) => ({ ok: false, reason });
  if (!packaged) return fail('not a packaged app');
  const bundle = bundlePathFrom(execPath);
  if (!bundle) return fail(`not running from an app bundle (${execPath})`);
  // A copy run from the disk image itself is refused by the write check below.
  if (bundle.includes('/AppTranslocation/')) return fail(`runs from a translocated copy (${bundle})`);
  try {
    fsImpl.accessSync(path.dirname(bundle), fs.constants.W_OK);
    fsImpl.accessSync(bundle, fs.constants.W_OK);
  } catch {
    return fail(`cannot write ${bundle}`);
  }
  onStart();
  let stage;
  try {
    await sweep({ dmg, bundle, execFile, fsImpl }).catch((e) => log(`shell-update: could not clear an earlier attempt (${e && e.message})`));
    stage = await stageFrom({ dmg, bundle, execFile, fsImpl });
    const child = spawn('/bin/sh', ['-c', SWAP_SCRIPT, 'varic-update', String(pid), stage, bundle, openBin], { detached: true, stdio: 'ignore' });
    // Spawn failures arrive as an event, after this process may already be quitting.
    child.on('error', (e) => log(`shell-update: the install helper failed to start (${e && e.message})`));
    child.unref();
  } catch (e) {
    if (stage) fsImpl.rmSync(stage, { recursive: true, force: true });
    return fail(e && e.message ? e.message : 'in-place install failed');
  }
  quit();
  return { ok: true, how: 'in-place' };
}

module.exports = { installInPlace, bundlePathFrom, SWAP_SCRIPT };
