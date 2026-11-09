const { test } = require('node:test');
const assert = require('node:assert');
const fs = require('fs');
const os = require('os');
const path = require('path');

// Fresh module per test (it holds a module-level _logPath). require.cache reset.
function freshLogfile() {
  const p = require.resolve('../lib/logfile');
  delete require.cache[p];
  return require('../lib/logfile');
}

function tmpDir() {
  return fs.mkdtempSync(path.join(os.tmpdir(), 'varic-logfile-'));
}

test('appendLog writes a formatted, human-readable line', () => {
  const lf = freshLogfile();
  const dir = tmpDir();
  lf.init(dir);
  lf.appendLog({ source: 'backend', stream: 'stderr', line: 'boom', ts: 0 });
  const out = fs.readFileSync(lf.logFilePath(), 'utf8');
  assert.equal(out, '1970-01-01T00:00:00.000Z [backend/stderr] boom\n');
});

test('missing source/stream default to system/stdout', () => {
  const lf = freshLogfile();
  const dir = tmpDir();
  lf.init(dir);
  lf.appendLog({ line: 'hi', ts: 0 });
  const out = fs.readFileSync(lf.logFilePath(), 'utf8');
  assert.match(out, /\[system\/stdout\] hi\n$/);
});

test('rotation past the size cap rolls to varic.log.1 and starts fresh', () => {
  const lf = freshLogfile();
  const dir = tmpDir();
  lf.init(dir);
  // Seed the live log just over the cap so the NEXT append rotates.
  const big = 'x'.repeat(lf.MAX_BYTES + 1);
  fs.writeFileSync(lf.logFilePath(), big);
  lf.appendLog({ source: 'system', stream: 'stdout', line: 'after-rotate', ts: 0 });
  const rolled = lf.logFilePath() + '.1';
  assert.ok(fs.existsSync(rolled), 'rolled file exists');
  assert.equal(fs.readFileSync(rolled, 'utf8').length, big.length, 'rolled keeps the old content');
  const live = fs.readFileSync(lf.logFilePath(), 'utf8');
  assert.match(live, /\[system\/stdout\] after-rotate\n$/);
  assert.ok(live.length < big.length, 'live log is fresh, not appended to the old one');
});

test('size ring never exceeds KEEP files / KEEP*MAX_BYTES (writing >15MB)', () => {
  const lf = freshLogfile();
  const dir = tmpDir();
  lf.init(dir);
  // Each appended chunk is just over MAX_BYTES so EVERY append rotates. Write
  // enough chunks to roll well past the ring depth (KEEP rolls + extra).
  const chunk = 'y'.repeat(lf.MAX_BYTES + 1);
  for (let i = 0; i < lf.KEEP + 3; i++) {
    lf.appendLog({ source: 'system', stream: 'stdout', line: chunk, ts: 0 });
  }
  const logDir = path.dirname(lf.logFilePath());
  const files = fs.readdirSync(logDir).filter((n) => n.startsWith('varic.log'));
  assert.ok(files.length <= lf.KEEP, `ring keeps at most ${lf.KEEP} files, saw ${files.length}`);
  const total = files.reduce((sum, n) => sum + fs.statSync(path.join(logDir, n)).size, 0);
  // Hard ceiling: KEEP files, each rotated at MAX_BYTES, plus one in-flight line.
  assert.ok(total <= lf.KEEP * lf.MAX_BYTES + chunk.length + 256,
    `ring total ${total} stays within the ${lf.KEEP}*MAX_BYTES ceiling`);
});

test('init prunes a >7-day-old log file but keeps a fresh one', () => {
  const lf = freshLogfile();
  const dir = tmpDir();
  const logDir = path.join(dir, 'logs');
  fs.mkdirSync(logDir, { recursive: true });
  const stale = path.join(logDir, 'varic.log.2');
  const fresh = path.join(logDir, 'varic.log.1');
  fs.writeFileSync(stale, 'old');
  fs.writeFileSync(fresh, 'new');
  const old = Date.now() / 1000 - (lf.MAX_AGE_MS / 1000) - 3600; // 7d + 1h ago, seconds
  fs.utimesSync(stale, old, old);
  lf.init(dir);
  assert.ok(!fs.existsSync(stale), 'stale (>7d) file is pruned on init');
  assert.ok(fs.existsSync(fresh), 'fresh file is kept');
});

test('appender only reads the entry line/stream/source — never process.env', () => {
  const lf = freshLogfile();
  const dir = tmpDir();
  lf.init(dir);
  process.env.VARIC_FAKE_SECRET = 'sk-supersecret-should-never-appear';
  // A line that merely CONTAINS a fake secret string still only writes the line text.
  lf.appendLog({ source: 'runner:1', stream: 'stdout', line: 'token=sk-printed-by-child', ts: 0 });
  const out = fs.readFileSync(lf.logFilePath(), 'utf8');
  assert.ok(out.includes('token=sk-printed-by-child'), 'the literal line text is written');
  assert.ok(!out.includes('sk-supersecret-should-never-appear'), 'env is never serialized into the log');
  delete process.env.VARIC_FAKE_SECRET;
});

test('appendLog before init is a silent no-op (no throw)', () => {
  const lf = freshLogfile();
  assert.doesNotThrow(() => lf.appendLog({ line: 'x', ts: 0 }));
  assert.equal(lf.logFilePath(), '');
});
