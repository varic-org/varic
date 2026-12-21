// Update installs the downloaded, verified shell update (lib/shell-install.js), and whatever
// cannot install opens the download page instead (lib/updates.js installShellUpdate).
//
// Run: node --test test/shell_install.test.js
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { installStaged } = require('../lib/shell-install');
const updates = require('../lib/updates');

function rig() {
  const calls = [];
  return {
    calls,
    spawn: (file, args, opts) => { calls.push(['spawn', file, args, opts.detached]); return { unref: () => calls.push(['unref']) }; },
    openPath: (p) => { calls.push(['open', p]); return Promise.resolve(''); },
    relaunch: (p) => calls.push(['relaunch', p]),
    quit: () => calls.push(['quit']),
  };
}
const staged = (file) => ({ version: '1.0.5', dmgPath: file, sha256: 'x' });

test('windows: the installer runs silently, relaunching the app, and the app quits', () => {
  const r = rig();
  const out = installStaged({ staged: staged('C:/c/varic-1.0.5-x64-setup.exe'), platform: 'windows-x64', ...r });
  assert.deepEqual(out, { ok: true, how: 'installer' });
  assert.deepEqual(r.calls, [['spawn', 'C:/c/varic-1.0.5-x64-setup.exe', ['/S', '--updated', '--force-run'], true], ['unref'], ['quit']]);
});

test('linux AppImage: the new file replaces the running one, which relaunches after it quits', () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'shell-install-'));
  const target = path.join(dir, 'varic.AppImage');
  const dl = path.join(dir, 'varic-1.0.5-x86_64.AppImage');
  fs.writeFileSync(target, 'old');
  fs.writeFileSync(dl, 'new');
  const r = rig();
  const out = installStaged({ staged: staged(dl), platform: 'linux-x64', env: { APPIMAGE: target }, ...r });
  assert.deepEqual(out, { ok: true, how: 'appimage' });
  assert.equal(fs.readFileSync(target, 'utf8'), 'new');
  assert.equal(fs.statSync(target).mode & 0o777, 0o755);
  assert.deepEqual(r.calls, [['relaunch', target], ['quit']]);
  assert.deepEqual(fs.readdirSync(dir).sort(), ['varic-1.0.5-x86_64.AppImage', 'varic.AppImage'], 'no temp file left');
});

test('linux .deb (no APPIMAGE): nothing is touched', () => {
  const r = rig();
  const out = installStaged({ staged: staged('/c/x.AppImage'), platform: 'linux-x64', env: {}, ...r });
  assert.deepEqual(out, { ok: false, reason: 'not an AppImage install' });
  assert.deepEqual(r.calls, []);
});

test('macos: the app installs in place when it can, and nothing else runs', async () => {
  const r = rig();
  r.inPlace = async (dmg) => { r.calls.push(['in-place', dmg]); return { ok: true, how: 'in-place' }; };
  const out = await installStaged({ staged: staged('/c/varic-1.0.5-arm64.dmg'), platform: 'macos-arm64', ...r });
  assert.deepEqual(out, { ok: true, how: 'in-place' });
  assert.deepEqual(r.calls, [['in-place', '/c/varic-1.0.5-arm64.dmg']]);
});

test('macos: the disk-image fallback says to drag the app to Applications before it quits, even if the message fails', async () => {
  for (const fails of [false, true]) {
    const r = rig();
    const explain = async () => { r.calls.push(['explain']); if (fails) throw new Error('no window'); };
    const out = await installStaged({ staged: staged('/c/varic-1.0.5-arm64.dmg'), platform: 'macos-arm64', ...r, inPlace: async () => ({ ok: false, reason: 'translocated' }), explain });
    assert.deepEqual(out, { ok: true, how: 'dmg' });
    assert.deepEqual(r.calls, [['open', '/c/varic-1.0.5-arm64.dmg'], ['explain'], ['quit']]);
  }
});

test('macos: the message names the app and the steps', () => {
  const m = updates.dragToApplications('Varic UAT');
  assert.equal(m.message, 'Drag Varic UAT to Applications to finish the update');
  assert.match(m.detail, /drag Varic UAT onto Applications and choose Replace\. Then open Varic UAT from Applications\./);
});

test('macos: when in place is not possible (or throws), the verified disk image opens and the app quits', async () => {
  for (const inPlace of [async () => ({ ok: false, reason: 'runs from a disk image' }), async () => { throw new Error('boom'); }, undefined]) {
    const r = rig();
    const logs = [];
    const out = await installStaged({ staged: staged('/c/varic-1.0.5-arm64.dmg'), platform: 'macos-arm64', ...r, inPlace, log: (l) => logs.push(l) });
    assert.deepEqual(out, { ok: true, how: 'dmg' });
    assert.deepEqual(r.calls, [['open', '/c/varic-1.0.5-arm64.dmg'], ['quit']]);
    if (inPlace) assert.match(logs[0], /in-place install not possible \((runs from a disk image|boom)\), opening the disk image/);
  }
  const r2 = rig();
  r2.openPath = () => Promise.resolve('no app for it');
  const bad = await installStaged({ staged: staged('/c/a.dmg'), platform: 'macos-x64', ...r2 });
  assert.equal(bad.ok, false);
  assert.deepEqual(r2.calls, [], 'the app stays open');
});

test('nothing downloaded yet: nothing runs', () => {
  const r = rig();
  assert.deepEqual(installStaged({ staged: null, platform: 'windows-x64', ...r }), { ok: false, reason: 'nothing downloaded yet' });
  assert.deepEqual(r.calls, []);
});

test('Update with nothing installable opens the download page instead', async () => {
  const seen = [];
  const ctx = {
    shellCacheDir: fs.mkdtempSync(path.join(os.tmpdir(), 'shell-cache-')),
    shell: { openPath: () => '' }, relaunchAs: () => {}, quitApp: () => seen.push('quit'),
    openDownloadPage: () => seen.push('download page'), log: () => {},
  };
  const r = await updates.installShellUpdate(ctx, { platform: 'windows-x64', spawn: () => { throw new Error('never') } });
  assert.equal(r.ok, false);
  assert.deepEqual(seen, ['download page']);
});

// Once a press has quit, every later press on the same app joins it.
test('Update on macOS: a notice shows, a failed in-place install is logged and the disk image opens; later presses join it', async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'shell-cache-'));
  const dmg = path.join(dir, 'varic-1.0.5-arm64.dmg');
  fs.writeFileSync(dmg, 'bytes');
  const sha = require('../lib/shell-update').sha256File(dmg);
  fs.writeFileSync(path.join(dir, 'shell-update.json'), JSON.stringify({ version: '1.0.5', dmgPath: dmg, sha256: sha }));
  const bundle = path.join(fs.mkdtempSync(path.join(os.tmpdir(), 'apps-')), 'varic.app');
  fs.mkdirSync(bundle);
  const seen = [];
  class Notification {
    static isSupported() { return true; }
    constructor(o) { this.o = o; }
    show() { seen.push(['notify', this.o.title, this.o.body]); }
  }
  const ctx = {
    shellCacheDir: dir, packaged: true, Notification,
    shell: { openPath: (p) => { seen.push(['open', p]); return ''; } }, relaunchAs: () => {}, quitApp: () => seen.push(['quit']),
    openDownloadPage: () => seen.push(['download page']), log: (l) => seen.push(['log', l.line]),
  };
  const deps = { platform: 'macos-arm64', execPath: path.join(bundle, 'Contents', 'MacOS', 'varic'), execFile: async () => { throw new Error('no hdiutil') } };
  const first = updates.installShellUpdate(ctx, deps);
  assert.equal(updates.installShellUpdate(ctx, deps), first);
  assert.deepEqual(await first, { ok: true, how: 'dmg' });
  assert.equal(updates.installShellUpdate(ctx, deps), first, 'the app is quitting: no second prepare');
  assert.deepEqual(seen, [
    ['notify', 'Installing varic v1.0.5', 'Checking and copying it takes about a minute.'],
    ['log', 'shell-update: could not clear an earlier attempt (no hdiutil)'],
    ['log', 'shell-update: in-place install not possible (no hdiutil), opening the disk image'],
    ['open', dmg], ['quit'],
    ['log', 'shell-update: install started (dmg)'],
  ]);
});

test('a downloaded update this app already runs is removed', () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'shell-cache-'));
  const file = path.join(dir, 'varic-1.0.4-arm64.dmg');
  fs.writeFileSync(file, 'bytes');
  const sha = require('../lib/shell-update').sha256File(file);
  fs.writeFileSync(path.join(dir, 'shell-update.json'), JSON.stringify({ version: '1.0.4', dmgPath: file, sha256: sha }));
  updates.dropInstalled({ shellCacheDir: dir, appVersion: '1.0.5' });
  assert.equal(fs.existsSync(dir), false);
});

test('a detected update is downloaded in the background, then Update says it is ready', async () => {
  const shellUpdate = require('../lib/shell-update');
  const server = require('../lib/server');
  const saved = { ...shellUpdate };
  const savedVersion = server.version;
  const pushed = [];
  const logs = [];
  shellUpdate.checkShellUpdateAvailable = async () => ({ available: true, version: '9.9.9' });
  shellUpdate.checkForShellUpdate = async (o) => { pushed.push(['download', o.cacheDir, o.manifestUrl]); return { updated: true, version: '9.9.9' }; };
  shellUpdate.readStagedUpdate = () => ({ version: '9.9.9', dmgPath: '/c/x.dmg', sha256: 'x' });
  server.version = async () => ({ version: '9.9.9' });
  try {
    const ctx = {
      packaged: false, appVersion: '1.0.0', shellContractVersion: 22, shellCacheDir: '/c',
      refreshTray: () => {}, win: { isDestroyed: () => false, webContents: { send: (ch, v) => pushed.push([ch, v]) } },
      Notification: { isSupported: () => false }, log: (l) => logs.push(l.line), send: () => {},
    };
    process.env.VARIC_SHELL_MANIFEST_URL = 'https://feed.example/shell-manifest.json';
    updates.scheduleShellUpdateCheck(ctx);
    for (let i = 0; i < 50 && !pushed.some((p) => p[1] && p[1].ready); i++) await new Promise((r) => setTimeout(r, 10));
    assert.deepEqual(pushed, [
      ['shell-update-available', { version: '9.9.9', ready: false }],
      ['download', '/c', 'https://feed.example/shell-manifest.json'],
      ['shell-update-available', { version: '9.9.9', ready: true }],
    ]);
    assert.deepEqual(updates.shellUpdateAvailable(), { version: '9.9.9', ready: true });
  } finally {
    Object.assign(shellUpdate, saved);
    server.version = savedVersion;
    delete process.env.VARIC_SHELL_MANIFEST_URL;
  }
});
