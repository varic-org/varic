const { test } = require('node:test');
const assert = require('node:assert');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { isMachO, findMachO, resolveIdentity, signAll, presignMac } = require('../scripts/presign-mac');

const u32be = (...words) => { const b = Buffer.alloc(words.length * 4); words.forEach((w, i) => b.writeUInt32BE(w, i * 4)); return b; };

function scratch() {
  return fs.mkdtempSync(path.join(os.tmpdir(), 'presign-'));
}

function put(file, bytes, mode = 0o644) {
  fs.mkdirSync(path.dirname(file), { recursive: true });
  fs.writeFileSync(file, bytes, { mode });
  return file;
}

test('isMachO recognises thin and fat Mach-O and rejects look-alikes', () => {
  const d = scratch();
  assert.equal(isMachO(put(path.join(d, 'arm64'), Buffer.from([0xcf, 0xfa, 0xed, 0xfe, 0x0c, 0, 0, 1]))), true);
  assert.equal(isMachO(put(path.join(d, 'be32'), u32be(0xfeedface, 7))), true);
  assert.equal(isMachO(put(path.join(d, 'fat'), u32be(0xcafebabe, 2))), true);
  assert.equal(isMachO(put(path.join(d, 'fat64'), u32be(0xcafebabf, 2))), true);
  // A Java class shares 0xcafebabe; its next word is the class version (>= 45), not an arch count.
  assert.equal(isMachO(put(path.join(d, 'A.class'), u32be(0xcafebabe, 0x00000034))), false);
  assert.equal(isMachO(put(path.join(d, 'img.png'), Buffer.from('\x89PNG\r\n\x1a\n'))), false);
  assert.equal(isMachO(put(path.join(d, 'short'), Buffer.from([0xcf, 0xfa]))), false);
  assert.equal(isMachO(put(path.join(d, 'empty'), Buffer.alloc(0))), false);
});

test('findMachO walks only the five runtime dirs, skips symlinks and data, deepest first', () => {
  const res = scratch();
  const macho = Buffer.from([0xcf, 0xfa, 0xed, 0xfe, 0x0c, 0, 0, 1]);
  const deep = put(path.join(res, 'py-runtime', 'lib', 'python3.12', 'lib-dynload', '_ssl.so'), macho);
  const shallow = put(path.join(res, 'pi-cli', 'rg'), macho, 0o755);
  put(path.join(res, 'claude-cli', 'bin', 'claude'), macho, 0o755);
  put(path.join(res, 'py-runtime', 'share', 'locale', 'x.mo'), Buffer.from([0xde, 0x12, 0x04, 0x95, 0, 0, 0, 0]));
  put(path.join(res, 'app.asar.unpacked', 'native.node'), macho);
  put(path.join(res, 'py', 'elsewhere.so'), macho);
  fs.symlinkSync(deep, path.join(res, 'pi-cli', 'link.so'));

  const found = findMachO(res);
  assert.deepEqual(found.map((f) => path.relative(res, f)).sort(), [
    path.join('claude-cli', 'bin', 'claude'),
    path.join('pi-cli', 'rg'),
    path.join('py-runtime', 'lib', 'python3.12', 'lib-dynload', '_ssl.so'),
  ]);
  assert.equal(found[0], deep);
  assert.equal(found.at(-1), shallow);
});

function fakePackager(opts = {}) {
  return {
    platformSpecificBuildOptions: { entitlementsInherit: 'build/entitlements.mac.plist', ...opts },
    codeSigningInfo: { value: Promise.resolve({ keychainFile: '/k/ci.keychain' }) },
    projectDir: '/proj',
    appInfo: { productFilename: 'Varic UAT' },
  };
}

test('resolveIdentity mirrors electron-builder: same lookup, same keychain, same skips', async () => {
  const calls = [];
  const findIdentity = async (type, qualifier, keychain) => {
    calls.push([type, qualifier, keychain]);
    return type === 'Developer ID Application' ? { hash: 'ABC123', name: 'Developer ID Application: X' } : null;
  };
  assert.deepEqual(await resolveIdentity(fakePackager(), { findIdentity, isSignAllowed: () => true }),
    { identity: 'ABC123', keychain: '/k/ci.keychain' });
  assert.deepEqual(calls, [['Developer ID Application', undefined, '/k/ci.keychain']]);

  const none = async () => null;
  assert.equal(await resolveIdentity(fakePackager(), { findIdentity: none, isSignAllowed: () => true }), null);
  assert.equal(await resolveIdentity(fakePackager(), { findIdentity, isSignAllowed: () => false }), null);
  assert.equal(await resolveIdentity(fakePackager({ identity: null }), { findIdentity, isSignAllowed: () => true }), null);
});

test('resolveIdentity falls back to a Mac Developer identity like electron-builder', async () => {
  const findIdentity = async (type) => (type === 'Mac Developer' ? { hash: 'DEV1' } : null);
  assert.deepEqual(await resolveIdentity(fakePackager(), { findIdentity, isSignAllowed: () => true }),
    { identity: 'DEV1', keychain: '/k/ci.keychain' });
});

const base = { identity: 'ABC', keychain: '/k', entitlements: '/e.plist', backoffMs: 0 };

test('signAll passes the hardened-runtime codesign args and keeps the pool bound', async () => {
  let live = 0;
  let peak = 0;
  const seen = [];
  const run = async (args) => {
    live += 1;
    peak = Math.max(peak, live);
    seen.push(args);
    await new Promise((r) => setTimeout(r, 5));
    live -= 1;
  };
  const files = Array.from({ length: 20 }, (_, i) => `/f/${i}`);
  await signAll(files, { ...base, jobs: 3, run });
  assert.equal(peak, 3);
  assert.equal(seen.length, 20);
  assert.deepEqual(seen.find((a) => a.at(-1) === '/f/0'), [
    '--sign', 'ABC', '--force', '--timestamp', '--options', 'runtime',
    '--entitlements', '/e.plist', '--keychain', '/k', '/f/0',
  ]);
});

test('signAll retries a flaky timestamp, then throws naming the file that kept failing', async () => {
  const tries = {};
  const run = async (args) => {
    const f = args.at(-1);
    tries[f] = (tries[f] || 0) + 1;
    if (f === '/flaky' && tries[f] < 3) throw new Error('A timestamp was expected but was not found');
    if (f === '/broken') throw new Error('bad file');
  };
  await signAll(['/flaky', '/ok'], { ...base, jobs: 2, run });
  assert.equal(tries['/flaky'], 3);
  assert.equal(tries['/ok'], 1);

  await assert.rejects(signAll(['/broken'], { ...base, jobs: 1, run }), /\/broken[\s\S]*bad file/);
  assert.equal(tries['/broken'], 3);
});

test('presignMac signs the lane-named app and does nothing off macOS or without an identity', async () => {
  const out = scratch();
  const res = path.join(out, 'Varic UAT.app', 'Contents', 'Resources');
  put(path.join(res, 'mise', 'mise'), Buffer.from([0xcf, 0xfa, 0xed, 0xfe, 0x0c, 0, 0, 1]), 0o755);
  const signed = [];
  const deps = {
    findIdentity: async () => ({ hash: 'ABC' }),
    isSignAllowed: () => true,
    run: async (args) => { signed.push(args); },
    log: () => {},
  };
  const ctx = { electronPlatformName: 'darwin', appOutDir: out, packager: fakePackager() };

  await presignMac({ ...ctx, electronPlatformName: 'linux' }, deps);
  await presignMac(ctx, { ...deps, findIdentity: async () => null });
  assert.equal(signed.length, 0);

  await presignMac(ctx, deps);
  assert.equal(signed.length, 1);
  assert.equal(signed[0].at(-1), path.join(res, 'mise', 'mise'));
  assert.ok(signed[0].includes(path.join('/proj', 'build', 'entitlements.mac.plist')));
});
