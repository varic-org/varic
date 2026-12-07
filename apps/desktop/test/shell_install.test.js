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

test('macos: the verified disk image opens and the app quits', async () => {
  const r = rig();
  const out = await installStaged({ staged: staged('/c/varic-1.0.5-arm64.dmg'), platform: 'macos-arm64', ...r });
  assert.deepEqual(out, { ok: true, how: 'dmg' });
  assert.deepEqual(r.calls, [['open', '/c/varic-1.0.5-arm64.dmg'], ['quit']]);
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
      Notification: { isSupported: () => false }, log: (l) => logs.push(l.line),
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
