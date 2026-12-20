const { test } = require('node:test');
const assert = require('node:assert');
const fs = require('fs');
const os = require('os');
const path = require('path');
const cfg = require('../lib/config');

function tmp() {
  return fs.mkdtempSync(path.join(os.tmpdir(), 'cfg-'));
}

test('loadConfig returns null when absent', () => {
  assert.equal(cfg.loadConfig(tmp()), null);
});

test('debug defaults to false', () => {
  const dir = tmp();
  fs.writeFileSync(cfg.configPath(dir), '{}');
  assert.equal(cfg.loadConfig(dir).debug, false);
});

test('setDebug persists the flag and preserves other fields', () => {
  const dir = tmp();
  fs.writeFileSync(cfg.configPath(dir), JSON.stringify({ configured: true }));
  cfg.setDebug(dir, true);
  const loaded = cfg.loadConfig(dir);
  assert.equal(loaded.debug, true);
  assert.equal(loaded.configured, true); // not clobbered
  cfg.setDebug(dir, false);
  assert.equal(cfg.loadConfig(dir).debug, false);
});

test('setDebug works with no prior config (writes from defaults)', () => {
  const dir = tmp();
  cfg.setDebug(dir, true);
  assert.equal(cfg.loadConfig(dir).debug, true);
});

test('setTeamNudge keeps the fields it knows, of their types, and every other setting', () => {
  const dir = tmp();
  cfg.setDebug(dir, true);
  cfg.setTeamNudge(dir, { first: 5, shown: 2, never: 'yes', extra: 'x' });
  assert.deepEqual(cfg.loadConfig(dir), { debug: true, teamNudge: { first: 5, shown: 2 } });
  cfg.setTeamNudge(dir, null);
  assert.deepEqual(cfg.loadConfig(dir).teamNudge, {});
});
