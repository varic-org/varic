// Two apps on one Mac: "Varic UAT" (lane uat) and "Varic" (lane production) install side by
// side, so every name the OS keys an app on — bundle id, app name (and with it userData, the
// single-instance lock, the keychain item), URL scheme, artifact names — comes from the lane.
// Production keeps its identity byte for byte: existing installs must keep updating in place.
const { test } = require('node:test');
const assert = require('node:assert');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { identityFor } = require('../lib/environments');
const { builderConfig, bakeBuildConfig } = require('../scripts/before-pack');
const { build } = require('../package.json');

test('production is the identity package.json already names', () => {
  const id = identityFor('production');
  assert.equal(id.appId, build.appId);
  assert.equal(id.productName, build.productName);
  assert.deepEqual([id.scheme], build.protocols[0].schemes);
  assert.equal(id.artifact, 'varic');
});

test('uat is a different app on every key the OS uses', () => {
  const uat = identityFor('uat');
  const prod = identityFor('production');
  for (const key of ['appId', 'productName', 'scheme', 'artifact']) assert.notEqual(uat[key], prod[key], key);
  assert.equal(uat.appId, 'ai.varic.desktop.uat');
  assert.equal(uat.productName, 'Varic UAT');
  assert.equal(uat.scheme, 'varic-uat');
});

test('the lanes keep their own data, keychain item and runner scratch paths', () => {
  const prod = identityFor('production');
  const uat = identityFor('uat');
  // Production's Electron app name is package.json's `name` (no productName ships in it): what
  // its userData and "varic-desktop Safe Storage" keychain item are named after today.
  assert.equal(prod.appName, require('../package.json').name);
  assert.equal(uat.appName, 'Varic UAT');
  assert.equal(prod.tag, '', 'production keeps the original scratch paths byte for byte');
  assert.equal(uat.tag, '-uat');
});

test('a source run (no baked lane) keeps the current identity', () => {
  assert.deepEqual(identityFor(null), identityFor('production'));
  assert.deepEqual(identityFor('local'), identityFor('production'));
});

test('the production build config is package.json\'s, unchanged', () => {
  assert.deepEqual(builderConfig(build, 'production'), build);
});

test('the uat build config renames the app, its scheme, its data dir and its files', () => {
  const cfg = builderConfig(build, 'uat');
  assert.equal(cfg.appId, 'ai.varic.desktop.uat');
  assert.equal(cfg.productName, 'Varic UAT');
  assert.deepEqual(cfg.protocols, [{ name: 'Varic UAT', schemes: ['varic-uat'] }]);
  // Electron names userData (and so the single-instance lock) from the SHIPPED package.json.
  assert.equal(cfg.extraMetadata.productName, 'Varic UAT');
  assert.equal(cfg.dmg.artifactName, 'varic-uat-${version}-${arch}.${ext}');
  assert.equal(cfg.nsis.artifactName, 'varic-uat-${version}-${arch}-setup.${ext}');
  assert.equal(cfg.linux.artifactName, 'varic-uat-${version}-${arch}.${ext}');
  assert.equal(cfg.linux.executableName, 'varic-uat');
  // Everything else is the shared build: same hooks, same files, same signing.
  assert.equal(cfg.beforePack, build.beforePack);
  assert.deepEqual(cfg.mac, build.mac);
  assert.deepEqual(cfg.extraResources, build.extraResources);
  assert.equal(build.appId, 'ai.varic.desktop', 'package.json itself is never rewritten');
});

test('the dist scripts build from the lane-aware config', () => {
  const { scripts } = require('../package.json');
  for (const name of ['dist', 'dist:mac', 'dist:win', 'dist:linux']) {
    assert.match(scripts[name], /--config electron-builder\.config\.js/, name);
  }
  const cfg = path.join(__dirname, '..', 'electron-builder.config.js');
  const prev = process.env.VARIC_ENV;
  process.env.VARIC_ENV = 'uat';
  try {
    delete require.cache[require.resolve(cfg)];
    assert.equal(require(cfg).appId, 'ai.varic.desktop.uat');
  } finally {
    if (prev === undefined) delete process.env.VARIC_ENV; else process.env.VARIC_ENV = prev;
    delete require.cache[require.resolve(cfg)];
  }
});

test('the baked bundle id is the lane\'s, so MDM reads the right app\'s profile', () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'bake-id-'));
  const { out } = bakeBuildConfig(dir, {
    VARIC_ENV: 'uat',
    VARIC_LANE_UAT_API_URL: 'https://staging.example.test',
    VARIC_LANE_UAT_OTA_BASE: 'https://staging.example.test/desktop',
  });
  assert.equal(require(out).appId, 'ai.varic.desktop.uat');
});
