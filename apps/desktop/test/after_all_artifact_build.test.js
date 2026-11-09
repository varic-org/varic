// The .dmg the build ships is re-compressed to ULMO after electron-builder writes it, and
// the blockmap that described the old bytes goes with them. hdiutil is stubbed: these are
// the hook's decisions, not Apple's tool.
const { test } = require('node:test');
const assert = require('node:assert');
const fs = require('fs');
const os = require('os');
const path = require('path');

const hook = require('../scripts/after-all-artifact-build');

function dist(t) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'varic-dist-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const f = (name, body = 'udzo') => { fs.writeFileSync(path.join(dir, name), body); return path.join(dir, name); };
  return { dir, dmg: f('varic-1.0.0-arm64.dmg'), map: f('varic-1.0.0-arm64.dmg.blockmap'), zip: f('varic-1.0.0-arm64.zip') };
}

// A stand-in hdiutil: `convert` writes the -o file, `verify` checks it exists.
function fakeHdiutil(calls, fail = '') {
  return (args) => {
    calls.push(args);
    if (args[0] === fail) throw new Error(`hdiutil ${fail} failed`);
    if (args[0] === 'convert') fs.writeFileSync(args[args.indexOf('-o') + 1], 'ulmo');
    if (args[0] === 'verify') assert.ok(fs.existsSync(args[1]));
  };
}

test('each .dmg is converted to ULMO, verified, and replaced in place; its blockmap goes', (t) => {
  const { dir, dmg, map, zip } = dist(t);
  const calls = [];
  const artifacts = [dmg, map, zip];
  hook.compressDmgs(artifacts, 'darwin', fakeHdiutil(calls));
  assert.deepEqual(calls.map((c) => c[0]), ['convert', 'verify']);
  assert.deepEqual(calls[0].slice(0, 4), ['convert', dmg, '-format', 'ULMO']);
  assert.equal(fs.readFileSync(dmg, 'utf8'), 'ulmo');
  assert.equal(fs.existsSync(map), false);
  assert.equal(fs.readFileSync(zip, 'utf8'), 'udzo', 'only a .dmg is touched');
  assert.deepEqual(artifacts, [dmg, zip]);
  assert.deepEqual(fs.readdirSync(dir).sort(), ['varic-1.0.0-arm64.dmg', 'varic-1.0.0-arm64.zip']);
});

test('off macOS the hook does nothing: there is no hdiutil and no .dmg', (t) => {
  const { dmg, map } = dist(t);
  const calls = [];
  for (const platform of ['linux', 'win32']) hook.compressDmgs([dmg, map], platform, fakeHdiutil(calls));
  assert.equal(calls.length, 0);
  assert.equal(fs.readFileSync(dmg, 'utf8'), 'udzo');
  assert.ok(fs.existsSync(map));
});

test('a failed convert or verify fails the build and leaves the original .dmg as it was', (t) => {
  for (const step of ['convert', 'verify']) {
    const { dir, dmg } = dist(t);
    assert.throws(() => hook.compressDmgs([dmg], 'darwin', fakeHdiutil([], step)), new RegExp(`hdiutil ${step} failed`));
    assert.equal(fs.readFileSync(dmg, 'utf8'), 'udzo', step);
    assert.equal(fs.readdirSync(dir).some((f) => f.includes('.ulmo')), false, `${step} left a temp image`);
  }
});

test('the hook is registered and publishes nothing new', async () => {
  const { build } = require('../package.json');
  assert.equal(build.afterAllArtifactBuild, 'scripts/after-all-artifact-build.js');
  assert.deepEqual(await hook.default({ artifactPaths: [] }), []);
});
