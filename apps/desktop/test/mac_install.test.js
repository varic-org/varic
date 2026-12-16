// macOS Update installs the verified disk image's app over the running one and reopens it
// (lib/mac-install.js); anything it cannot do safely leaves the app untouched.
//
// Run: node --test test/mac_install.test.js
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { execFileSync } = require('child_process');
const { installInPlace, bundlePathFrom, SWAP_SCRIPT } = require('../lib/mac-install');

const ID = 'ai.varic.desktop';

// A real bundle dir in a tmp "Applications", fake tools. Overrides: newId, verify, teams, detach,
// images (what `hdiutil info` lists), infoFails.
function rig(o = {}) {
  const apps = fs.mkdtempSync(path.join(os.tmpdir(), 'mac-install-'));
  const bundle = path.join(apps, 'varic.app');
  fs.mkdirSync(path.join(bundle, 'Contents', 'MacOS'), { recursive: true });
  const calls = [];
  let mp = null;
  const which = (p) => ((mp && p.startsWith(mp)) || path.basename(p).startsWith('.varic.app.update-') ? 'new' : 'running');
  const teams = o.teams || { running: 'TEAM1', new: 'TEAM1' };
  const listeners = {};
  const logs = [];
  const execFile = async (file, args) => {
    const tool = path.basename(file);
    if (tool === 'hdiutil' && args[0] === 'info') {
      calls.push(['info']);
      if (o.infoFails) throw new Error('hdiutil: info failed');
      return { stdout: '<plist/>', stderr: '' };
    }
    if (tool === 'plutil' && args[0] === '-convert') return { stdout: JSON.stringify({ images: o.images || [] }), stderr: '' };
    if (tool === 'hdiutil' && args[0] === 'attach') {
      mp = args[5];
      fs.mkdirSync(path.join(mp, 'varic.app'));
      fs.mkdirSync(path.join(mp, 'Applications'));
      calls.push(['attach', args[6]]);
      return { stdout: '', stderr: '' };
    }
    if (tool === 'hdiutil') {
      calls.push(['detach', ...(args[1] === mp ? [] : [args[1]]), ...args.slice(2)]);
      if (o.detachFails && !args.includes('-force')) throw new Error('busy');
      for (const n of fs.existsSync(args[1]) ? fs.readdirSync(args[1]) : []) fs.rmSync(path.join(args[1], n), { recursive: true, force: true });
      return { stdout: '', stderr: '' };
    }
    if (tool === 'plutil') {
      const w = which(args[args.length - 1]);
      calls.push(['plutil', w]);
      return { stdout: `${w === 'new' ? o.newId || ID : ID}\n`, stderr: '' };
    }
    if (tool === 'codesign' && args[0] === '--verify') {
      calls.push(['verify']);
      if (o.verifyFails) throw new Error('a sealed resource is missing or invalid');
      return { stdout: '', stderr: '' };
    }
    if (tool === 'codesign') {
      const w = which(args[2]);
      calls.push(['team', w]);
      return { stdout: '', stderr: `Executable=x\nTeamIdentifier=${teams[w]}\nSealed Resources version=2\n` };
    }
    if (tool === 'ditto') {
      fs.mkdirSync(args[1]);
      calls.push(['ditto']);
      return { stdout: '', stderr: '' };
    }
    throw new Error(`unexpected ${file}`);
  };
  const spawn = (file, args, opts) => {
    calls.push(['spawn', file, args.slice(2), opts.detached, opts.stdio]);
    if (o.spawnThrows) throw new Error('EAGAIN');
    return { unref: () => calls.push(['unref']), on: (ev, fn) => { listeners[ev] = fn; } };
  };
  const opts = {
    dmg: '/c/varic-1.0.5-arm64.dmg', packaged: true, execPath: path.join(bundle, 'Contents', 'MacOS', 'varic'),
    pid: 4242, execFile, spawn, quit: () => calls.push(['quit']), log: (l) => logs.push(l), onStart: () => calls.push(['start']),
  };
  return { apps, bundle, calls, logs, listeners, opts, mountpoint: () => mp };
}
const leftovers = (dir) => fs.readdirSync(dir).filter((n) => n !== 'varic.app');

test('bundlePathFrom: the .app around Contents/MacOS/<bin>, else null', () => {
  assert.equal(bundlePathFrom('/Applications/Varic UAT.app/Contents/MacOS/Varic UAT'), '/Applications/Varic UAT.app');
  assert.equal(bundlePathFrom('/usr/local/bin/electron'), null);
  assert.equal(bundlePathFrom('/Applications/varic.app/Contents/Frameworks/x'), null);
  assert.equal(bundlePathFrom(undefined), null);
});

test('happy path: attach, check id, copy beside, check signature and team on the copy, detach, hand the swap to a helper, quit', async () => {
  const r = rig();
  const out = await installInPlace(r.opts);
  assert.deepEqual(out, { ok: true, how: 'in-place' });
  const spawned = r.calls.find((c) => c[0] === 'spawn');
  const stage = spawned[2][2];
  assert.equal(path.dirname(stage), r.apps);
  assert.match(path.basename(stage), /^\.varic\.app\.update-[0-9a-f]{8}$/);
  assert.deepEqual(r.calls, [
    ['start'], ['info'],
    ['attach', '/c/varic-1.0.5-arm64.dmg'],
    ['plutil', 'running'], ['plutil', 'new'],
    ['ditto'],
    ['verify'], ['team', 'running'], ['team', 'new'],
    ['detach'],
    ['spawn', '/bin/sh', ['varic-update', '4242', stage, r.bundle, '/usr/bin/open'], true, 'ignore'],
    ['unref'], ['quit'],
  ]);
  assert.ok(fs.existsSync(stage), 'the staged copy waits for the helper');
  assert.equal(fs.existsSync(r.mountpoint()), false, 'mountpoint removed');
});

for (const [name, patch, reason] of [
  ['not packaged', { packaged: false }, /not a packaged app/],
  ['not in a bundle', { execPath: '/usr/local/bin/electron' }, /not running from an app bundle/],
  ['translocated', { execPath: '/private/var/folders/x/AppTranslocation/ABC/d/varic.app/Contents/MacOS/varic' }, /translocated/],
]) {
  test(`guard: ${name} → nothing runs`, async () => {
    const r = rig();
    const out = await installInPlace({ ...r.opts, ...patch });
    assert.equal(out.ok, false);
    assert.match(out.reason, reason);
    assert.deepEqual(r.calls, []);
  });
}

test('guard: the folder or the bundle is not writable → nothing runs', async () => {
  for (const deny of ['parent', 'bundle']) {
    const r = rig();
    const fsImpl = { ...fs, accessSync: (p) => { if ((deny === 'parent') === (p === r.apps)) throw new Error('EACCES'); } };
    const out = await installInPlace({ ...r.opts, fsImpl });
    assert.equal(out.ok, false);
    assert.match(out.reason, /cannot write/);
    assert.deepEqual(r.calls, []);
  }
});

test('another bundle id in the disk image (R736): never overwritten, image detached', async () => {
  const r = rig({ newId: 'ai.varic.desktop.uat' });
  const out = await installInPlace(r.opts);
  assert.equal(out.ok, false);
  assert.match(out.reason, /no app with bundle id ai\.varic\.desktop/);
  assert.deepEqual(r.calls.map((c) => c[0]), ['start', 'info', 'attach', 'plutil', 'plutil', 'detach']);
  assert.deepEqual(leftovers(r.apps), []);
});

test('a broken signature: fallback, image detached, the copy removed', async () => {
  const r = rig({ verifyFails: true });
  const out = await installInPlace(r.opts);
  assert.equal(out.ok, false);
  assert.match(out.reason, /sealed resource/);
  assert.deepEqual(r.calls.map((c) => c[0]), ['start', 'info', 'attach', 'plutil', 'plutil', 'ditto', 'verify', 'detach']);
  assert.deepEqual(leftovers(r.apps), []);
});

test('a different or missing signing team: fallback', async () => {
  for (const teams of [{ running: 'TEAM1', new: 'TEAM2' }, { running: 'not set', new: 'not set' }, { running: 'TEAM1', new: 'not set' }]) {
    const r = rig({ teams });
    const out = await installInPlace(r.opts);
    assert.equal(out.ok, false);
    assert.match(out.reason, /signing team differs/);
    assert.equal(r.calls.at(-1)[0], 'detach');
    assert.ok(!r.calls.some((c) => c[0] === 'quit'));
    assert.deepEqual(leftovers(r.apps), [], 'the checked copy is removed');
  }
});

test('the helper cannot start: the staged copy is removed and the app stays open', async () => {
  const r = rig({ spawnThrows: true });
  const out = await installInPlace(r.opts);
  assert.deepEqual(out, { ok: false, reason: 'EAGAIN' });
  assert.deepEqual(leftovers(r.apps), []);
  assert.ok(!r.calls.some((c) => c[0] === 'quit'));
});

test('an earlier attempt that never finished is cleared first: stale copies, our mounts, the user-opened image', async () => {
  const r = rig({ images: [] });
  for (const n of ['.varic.app.update-dead', 'varic.app.old-123', 'other.app']) fs.mkdirSync(path.join(r.apps, n));
  const stuck = fs.mkdtempSync(path.join(os.tmpdir(), 'varic-update-'));
  r.opts.execFile = ((inner) => async (file, args) => {
    if (args[0] === '-convert') {
      return { stdout: JSON.stringify({ images: [
        { 'image-path': '/c/varic-1.0.5-arm64.dmg', 'system-entities': [{ 'dev-entry': '/dev/disk9' }, { 'mount-point': '/Volumes/varic' }] },
        { 'image-path': '/c/other.dmg', 'system-entities': [{ 'mount-point': stuck }] },
        { 'image-path': '/x/unrelated.dmg', 'system-entities': [{ 'mount-point': '/Volumes/unrelated' }] },
      ] }), stderr: '' };
    }
    return inner(file, args);
  })(r.opts.execFile);
  const out = await installInPlace(r.opts);
  assert.equal(out.ok, true);
  assert.deepEqual(r.calls.slice(0, 4), [['start'], ['info'], ['detach', '/Volumes/varic'], ['detach', stuck]]);
  assert.equal(fs.existsSync(stuck), false, 'our stale mountpoint removed');
  assert.ok(!r.calls.some((c) => c[1] === '/Volumes/unrelated'));
  assert.deepEqual(fs.readdirSync(r.apps).filter((n) => !n.startsWith('.varic.app.update-')).sort(), ['other.app', 'varic.app']);
  assert.equal(fs.readdirSync(r.apps).filter((n) => n.startsWith('.varic.app.update-')).length, 1, 'only the fresh stage');
});

test('clearing an earlier attempt fails: logged, the install goes on', async () => {
  const r = rig({ infoFails: true });
  assert.equal((await installInPlace(r.opts)).ok, true);
  assert.match(r.logs[0], /could not clear an earlier attempt \(hdiutil: info failed\)/);
});

test('guards refuse before anything shows: onStart is not called', async () => {
  const r = rig();
  await installInPlace({ ...r.opts, packaged: false });
  assert.deepEqual(r.calls, []);
});

test('a helper that fails to start later is logged, not thrown', async () => {
  const r = rig();
  await installInPlace(r.opts);
  r.listeners.error(new Error('ENOENT'));
  assert.match(r.logs.at(-1), /install helper failed to start \(ENOENT\)/);
});

test('a busy disk image is detached with -force', async () => {
  const r = rig({ detachFails: true });
  const out = await installInPlace(r.opts);
  assert.equal(out.ok, true);
  assert.deepEqual(r.calls.filter((c) => c[0] === 'detach'), [['detach'], ['detach', '-force']]);
});

// The real helper script, against tmp dirs. `open` is a stub that records what it was given.
function runSwap({ withStage = true } = {}) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'mac-swap-'));
  const target = path.join(dir, 'varic.app');
  const stage = path.join(dir, '.varic.app.update-x');
  fs.mkdirSync(target);
  fs.writeFileSync(path.join(target, 'v'), 'old');
  if (withStage) { fs.mkdirSync(stage); fs.writeFileSync(path.join(stage, 'v'), 'new'); }
  const opened = path.join(dir, 'opened');
  const open = path.join(dir, 'open.sh');
  // Records what it opened and whether the old copy still existed then (it must: reopen first).
  fs.writeFileSync(open, `#!/bin/sh\necho "$1" >> "${opened}"\nls "${dir}" | grep -c 'old-' >> "${opened}"\n`, { mode: 0o755 });
  const dead = execFileSync('/bin/sh', ['-c', 'echo $$']).toString().trim();
  try { execFileSync('/bin/sh', ['-c', SWAP_SCRIPT, 'varic-update', dead, stage, target, open]); } catch { /* exit 1 is checked below */ }
  return { dir, target, opened: fs.readFileSync(opened, 'utf8').trim().split('\n'), names: fs.readdirSync(dir).sort() };
}

test('helper script: once the app is gone it swaps the bundle in and reopens it', () => {
  const s = runSwap();
  assert.equal(fs.readFileSync(path.join(s.target, 'v'), 'utf8'), 'new');
  assert.deepEqual(s.opened, [s.target, '1'], 'reopened while the old copy still existed');
  assert.deepEqual(s.names, ['open.sh', 'opened', 'varic.app'], 'no stage or old copy left');
});

test('helper script: the new bundle cannot move in → the old one is put back and reopened', () => {
  const s = runSwap({ withStage: false });
  assert.equal(fs.readFileSync(path.join(s.target, 'v'), 'utf8'), 'old');
  assert.deepEqual(s.opened, [s.target, '0']);
  assert.deepEqual(s.names, ['open.sh', 'opened', 'varic.app']);
});
