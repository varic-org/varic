// Which copy of claude/codex a run drives — the thing that used to differ
// between dev and release and cost an afternoon.
//
// Dev used to resolve NO bundled dir, so a source checkout ran whatever was on the
// developer's PATH: a different claude than release ships (2.1.239 installed vs the
// 2.1.186 pin), and for codex usually nothing at all, surfacing as
// `spawn codex ENOENT` on the Connect button. These pin the resolution rules so the
// dev/release split cannot silently come back.
const { test } = require('node:test');
const assert = require('node:assert');
const fs = require('fs');
const os = require('os');
const path = require('path');

const hostenv = require('../lib/hostenv');

// Each test drives claudeBinDir through env, so the process-wide env is restored
// rather than leaked into whatever runs next in the same node --test process.
function withEnv(vars, fn) {
  const saved = {};
  for (const [k, v] of Object.entries(vars)) {
    saved[k] = process.env[k];
    if (v === undefined) delete process.env[k];
    else process.env[k] = v;
  }
  try { return fn(); } finally {
    for (const [k, v] of Object.entries(saved)) {
      if (v === undefined) delete process.env[k];
      else process.env[k] = v;
    }
  }
}

function tmpBinDir(names) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'varic-clis-'));
  for (const n of names) {
    fs.writeFileSync(path.join(dir, n), '#!/bin/sh\necho stub\n', { mode: 0o755 });
  }
  return dir;
}

test('dev resolves the staged bundle dir, not undefined', () => {
  const dir = tmpBinDir(['claude', 'codex']);
  withEnv({ VARIC_CLI_BIN_DIR: dir, VARIC_USE_SYSTEM_CLIS: undefined }, () => {
    assert.equal(hostenv.claudeBinDir(false), dir);
  });
});

test('dev falls back to PATH when nothing has been staged — the old behaviour', () => {
  // An absent dir must yield undefined rather than a path to nothing: callers turn a
  // dir into `<dir>/codex` and would hand execve a file that does not exist.
  const missing = path.join(os.tmpdir(), 'varic-clis-does-not-exist-' + process.pid);
  withEnv({ VARIC_CLI_BIN_DIR: missing, VARIC_USE_SYSTEM_CLIS: undefined }, () => {
    assert.equal(hostenv.claudeBinDir(false), undefined);
    assert.equal(hostenv.bundledCmd(false, 'codex', 'linux'), 'codex');
    assert.equal(hostenv.claudeCmd(false, 'linux'), 'claude');
  });
});

test('VARIC_USE_SYSTEM_CLIS=1 opts out even when the bundle is staged', () => {
  const dir = tmpBinDir(['claude', 'codex']);
  withEnv({ VARIC_CLI_BIN_DIR: dir, VARIC_USE_SYSTEM_CLIS: '1' }, () => {
    assert.equal(hostenv.claudeBinDir(false), undefined);
    assert.equal(hostenv.bundledCmd(false, 'codex', 'linux'), 'codex');
  });
});

test('every CLI resolves to the staged binary by absolute path', () => {
  const dir = tmpBinDir(['claude', 'codex']);
  withEnv({ VARIC_CLI_BIN_DIR: dir, VARIC_USE_SYSTEM_CLIS: undefined }, () => {
    assert.equal(hostenv.claudeCmd(false, 'linux'), path.join(dir, 'claude'));
    assert.equal(hostenv.bundledCmd(false, 'codex', 'linux'), path.join(dir, 'codex'));
  });
});

test('a PARTIAL bundle falls back per binary instead of spawning a missing file', () => {
  // One bundle script succeeding and another failing must not turn the Connect
  // button into an ENOENT on an absolute path — the guard is per binary, not per dir.
  const dir = tmpBinDir(['claude']);
  withEnv({ VARIC_CLI_BIN_DIR: dir, VARIC_USE_SYSTEM_CLIS: undefined }, () => {
    assert.equal(hostenv.claudeCmd(false, 'linux'), path.join(dir, 'claude'));
    assert.equal(hostenv.bundledCmd(false, 'codex', 'linux'), 'codex');
  });
});

test('packaged still resolves resourcesPath and ignores the dev overrides', () => {
  const saved = process.resourcesPath;
  const res = fs.mkdtempSync(path.join(os.tmpdir(), 'varic-res-'));
  fs.mkdirSync(path.join(res, 'claude-cli', 'bin'), { recursive: true });
  Object.defineProperty(process, 'resourcesPath', { value: res, configurable: true });
  try {
    withEnv({ VARIC_CLI_BIN_DIR: '/tmp/ignored', VARIC_USE_SYSTEM_CLIS: '1' }, () => {
      assert.equal(hostenv.claudeBinDir(true), path.join(res, 'claude-cli', 'bin'));
    });
  } finally {
    if (saved === undefined) delete process.resourcesPath;
    else Object.defineProperty(process, 'resourcesPath', { value: saved, configurable: true });
  }
});

// ── Windows: a staged binary only counts under an extension Windows can exec ──
//
// The bug these pin: bundle-*.sh staged the PE as `claude`, fs.existsSync said yes,
// bundledCmd handed back the absolute path, and every spawn died with ENOENT because
// CreateProcess resolves an image by SUFFIX. The existence guard — whose whole job is
// to fall back to the system copy rather than spawn a file that isn't there — reported
// a complete bundle, so the fallback never ran. Git Bash execs the extensionless file
// happily, which is why `dev.sh` printed "claude: bundled 2.1.186" over a bundle no
// child process on that machine could start.

test('win32 resolves the staged .exe', () => {
  const dir = tmpBinDir(['claude.exe', 'codex.exe']);
  withEnv({ VARIC_CLI_BIN_DIR: dir, VARIC_USE_SYSTEM_CLIS: undefined }, () => {
    assert.equal(hostenv.claudeCmd(false, 'win32'), path.join(dir, 'claude.exe'));
    assert.equal(hostenv.bundledCmd(false, 'codex', 'win32'), path.join(dir, 'codex.exe'));
  });
});

test('win32 treats an EXTENSIONLESS staged binary as not bundled', () => {
  // The regression itself. Windows cannot spawn this file, so calling it bundled is
  // strictly worse than calling it absent: absent falls back to PATH, bundled ENOENTs.
  const dir = tmpBinDir(['claude', 'codex']);
  withEnv({ VARIC_CLI_BIN_DIR: dir, VARIC_USE_SYSTEM_CLIS: undefined }, () => {
    assert.equal(hostenv.claudeCmd(false, 'win32'), 'claude');
    assert.equal(hostenv.bundledCmd(false, 'codex', 'win32'), 'codex');
  });
});

test('win32 accepts a .cmd/.bat wrapper too', () => {
  // npm-installed CLIs land as shims, not PEs; PATHEXT runs those, so they count.
  const dir = tmpBinDir(['codex.cmd', 'claude.bat']);
  withEnv({ VARIC_CLI_BIN_DIR: dir, VARIC_USE_SYSTEM_CLIS: undefined }, () => {
    assert.equal(hostenv.bundledCmd(false, 'codex', 'win32'), path.join(dir, 'codex.cmd'));
    assert.equal(hostenv.bundledCmd(false, 'claude', 'win32'), path.join(dir, 'claude.bat'));
  });
});

test('posix is unchanged: a bare name, no extension hunting', () => {
  const dir = tmpBinDir(['claude', 'claude.exe']);
  withEnv({ VARIC_CLI_BIN_DIR: dir, VARIC_USE_SYSTEM_CLIS: undefined }, () => {
    assert.equal(hostenv.claudeCmd(false, 'darwin'), path.join(dir, 'claude'));
    assert.equal(hostenv.claudeCmd(false, 'linux'), path.join(dir, 'claude'));
  });
});
