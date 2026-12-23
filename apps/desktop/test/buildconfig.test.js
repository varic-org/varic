const { test } = require('node:test');
const assert = require('node:assert');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { bakeBuildConfig } = require('../scripts/before-pack');
const { readBakedVoiceToken, resolveVoiceToken } = require('../lib/buildconfig');
const { boxSpec } = require('../lib/backend/children');

// The bake needs the lane's hosts in the build env — example hosts, never a deployment's.
const UAT = {
  VARIC_ENV: 'uat',
  VARIC_LANE_UAT_API_URL: 'https://staging.example.test',
  VARIC_LANE_UAT_OTA_BASE: 'https://staging.example.test/desktop',
};

// before-pack.js bakes the shared voice/feedback token into a bundled module so the PACKAGED
// app (launched from Finder with a stripped env) can hand it to its server, which presents it
// to the hosted server with forwarded feedback. It must NOT reach the box agent.

test('bakeBuildConfig writes a requireable module carrying the token', () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'bake-'));
  const { out, voiceToken } = bakeBuildConfig(dir, { VOICE_TOKEN: 'tok-abc', ...UAT });
  assert.equal(voiceToken, 'tok-abc');
  assert.equal(require(out).voiceToken, 'tok-abc');
});

test('bakeBuildConfig bakes an empty token when VOICE_TOKEN is unset', () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'bake-empty-'));
  const { out, voiceToken } = bakeBuildConfig(dir, { ...UAT });
  assert.equal(voiceToken, '');
  assert.equal(require(out).voiceToken, '');
});

// The bake is where a build's backend is decided, and a packaged app cannot read an
// env var — so an unnamed environment must FAIL the build rather than default. The
// alternative is shipping customers at whichever host the fallback happened to be.

test('bakeBuildConfig bakes the environment alongside the token, and no backend choice', () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'bake-env-'));
  const { out, env, apiUrl } = bakeBuildConfig(dir, { VOICE_TOKEN: 't', ...UAT });
  assert.equal(env, 'uat');
  assert.equal(apiUrl, UAT.VARIC_LANE_UAT_API_URL);
  const baked = require(out);
  assert.equal(baked.env, 'uat');
  // The RESOLVED row is baked, not just the name: a packaged app cannot resolve a name.
  assert.equal(baked.apiUrl, UAT.VARIC_LANE_UAT_API_URL);
  assert.equal(baked.otaBase, UAT.VARIC_LANE_UAT_OTA_BASE);
  // A build has one backend: there is nothing to choose.
  assert.deepEqual(Object.keys(baked).sort(), ['apiUrl', 'appId', 'env', 'label', 'otaBase', 'voiceToken']);
  // The bundle id travels too (the lane's own app): the shipped package.json has no `build` key.
  assert.equal(baked.appId, require('../lib/environments').identityFor('uat').appId);
});

// electron-builder strips `build` from the package.json it ships. Reading `build.appId` there
// threw and the packaged app exited on every launch.
test('readAppId: the baked id when packaged, package.json from source, never a throw', () => {
  const { readAppId } = require('../lib/buildconfig');
  const fake = (files) => (name) => { if (name in files) return files[name]; throw new Error(`Cannot find module '${name}'`); };
  assert.equal(readAppId(fake({ './build-config.generated': { appId: 'ai.baked' }, '../package.json': { name: 'varic' } })), 'ai.baked');
  // What a packaged app's package.json looks like: no `build`.
  assert.equal(readAppId(fake({ './build-config.generated': { env: 'production' }, '../package.json': { name: 'varic' } })), '');
  assert.equal(readAppId(fake({ '../package.json': { build: { appId: 'ai.source' } } })), 'ai.source');
  assert.equal(readAppId(fake({})), '');
  assert.equal(readAppId(), require('../package.json').build.appId, 'from source, in this checkout');
  const main = fs.readFileSync(require.resolve('../main.js'), 'utf8');
  assert.doesNotMatch(main, /package\.json'\)\.build/, 'main.js never reads build.* from package.json');
  assert.match(main, /try \{ MANAGED = readManaged\(\{ bundleId: buildconfig\.readAppId\(\) \}\); \} catch/);
});

test('bakeBuildConfig bakes production with no server: the app asks on first launch', () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'bake-prod-'));
  const { out, env, apiUrl } = bakeBuildConfig(dir, {
    VARIC_ENV: 'production', VARIC_LANE_PRODUCTION_API_URL: 'https://app.example.test', VARIC_LANE_PRODUCTION_OTA_BASE: 'https://example.test/desktop/prod',
  });
  assert.deepEqual([env, apiUrl, require(out).apiUrl], ['production', null, null]);
  const src = fs.readFileSync(require.resolve('../scripts/before-pack.js'), 'utf8');
  assert.ok(src.includes("(API ${apiUrl || 'none (asks on first launch)'})"), 'the build log says the app has no server');
});

test('bakeBuildConfig bakes NO voice token into a build with no default server', () => {
  // 1.0.16's public app carried the token it was given; it had no server to send it to.
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'bake-prod-tok-'));
  const { out, voiceToken } = bakeBuildConfig(dir, {
    VOICE_TOKEN: 'tok-must-not-ship', VARIC_ENV: 'production', VARIC_LANE_PRODUCTION_OTA_BASE: 'https://example.test/desktop/prod',
  });
  assert.equal(voiceToken, '');
  assert.equal(require(out).voiceToken, '');
  assert.ok(!fs.readFileSync(out, 'utf8').includes('tok-must-not-ship'));
});

test('bakeBuildConfig REFUSES a lane whose host is not in the build env', () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'bake-nohost-'));
  assert.throws(() => bakeBuildConfig(dir, { VARIC_ENV: 'uat' }), /VARIC_LANE_UAT_API_URL/);
});

test('bakeBuildConfig REFUSES to build with VARIC_ENV unset', () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'bake-noenv-'));
  assert.throws(() => bakeBuildConfig(dir, { VOICE_TOKEN: 't' }), /VARIC_ENV is unset/);
});

test('bakeBuildConfig REFUSES an unknown environment', () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'bake-bad-'));
  assert.throws(() => bakeBuildConfig(dir, { VARIC_ENV: 'staging' }), /unknown lane/);
});

// localhost:5175 exists only on a developer machine — packaging it would ship an app
// that can never reach a backend.
test('bakeBuildConfig REFUSES to package the local lane', () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'bake-local-'));
  assert.throws(() => bakeBuildConfig(dir, { VARIC_ENV: 'local' }), /cannot be packaged/);
});

// ── resolveVoiceToken (what main.js hands the server) ──

test('resolveVoiceToken: shell env WINS over the baked file (dev override)', () => {
  assert.equal(resolveVoiceToken({ VOICE_TOKEN: 'from-shell' }, () => 'from-baked'), 'from-shell');
});

test('resolveVoiceToken: falls back to the baked token when no shell env', () => {
  assert.equal(resolveVoiceToken({}, () => 'from-baked'), 'from-baked');
});

test('resolveVoiceToken: returns "" when neither shell nor baked', () => {
  assert.equal(resolveVoiceToken({}, () => ''), '');
});

test('readBakedVoiceToken: "" when the generated module is absent (dev), else its .voiceToken', () => {
  assert.equal(readBakedVoiceToken(() => { throw new Error("Cannot find module './build-config.generated'"); }), '');
  assert.equal(readBakedVoiceToken(() => ({ voiceToken: 'baked-xyz' })), 'baked-xyz');
});

// ── the box agent never gets the hosted server's voice token ──

test('boxSpec NEVER carries VOICE_TOKEN, even if the parent env has it', () => {
  const prev = process.env.VOICE_TOKEN;
  process.env.VOICE_TOKEN = 'must-not-leak';
  try {
    const s = boxSpec({ env: process.env, python: 'python3', servicesDir: '/src', appDir: '/data', boxId: 1, port: 8787, boxToken: 'b', hostToken: 'h' });
    assert.equal(s.env.VOICE_TOKEN, undefined);
  } finally {
    if (prev === undefined) delete process.env.VOICE_TOKEN;
    else process.env.VOICE_TOKEN = prev;
  }
});
