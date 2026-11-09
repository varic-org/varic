const { test } = require('node:test');
const assert = require('node:assert');
const { MODEL_ENV, runnerSpawn, resolveUserPath, mergePath, childPath } = require('../lib/spawnargs');

const BASE = { python: 'python3', port: 8787, token: 'tok', repoRoot: '/repo', sourceRoot: '/src' };

test('runnerSpawn builds local-mode runner argv + env, under the runner\'s own tether', () => {
  const s = runnerSpawn(BASE);
  assert.deepEqual(s.args, [
    '-m', 'runner.tether', 'runner.main', 'start', '--token', 'tok', '--base-url', 'http://127.0.0.1:8787',
    // Two workstreams at once, like a box (host_demand.MAX_CONCURRENCY); an own model server
    // still serves one run at a time (ticket_claimability.pick_lane).
    '--max-concurrency', '2',
  ]);
  assert.equal(s.command, 'python3');
  assert.equal(s.env.VARIC_LOCAL_REPO, '/repo');
  assert.equal(s.env.VARIC_RUN_DB, '0');
  // Streams need base-branch mode or stream tickets run on classic job branches and
  // the stream branch is never created (parity with the cloud runner).
  assert.equal(s.env.VARIC_BASE_BRANCH, '1');
  assert.equal(s.env.PYTHONPATH, '/src');
  assert.equal(s.cwd, '/src');
});

// The runner starts from the whole of process.env and runs the user's repository. A model
// credential exported in the shell that launched the app would pay for a local project's
// ticket; the project's own arrives through the runner's credential fetch.
test('runnerSpawn carries no model credential, and no voice token, of the launching shell', () => {
  const names = [...MODEL_ENV, 'VOICE_TOKEN'];
  const saved = Object.fromEntries(names.map((n) => [n, process.env[n]]));
  for (const n of names) process.env[n] = 'from-the-shell';
  try {
    const s = runnerSpawn(BASE);
    for (const n of names) assert.equal(n in s.env, false, `${n} reached the runner`);
    assert.deepEqual(MODEL_ENV, ['ANTHROPIC_API_KEY', 'ANTHROPIC_AUTH_TOKEN', 'ANTHROPIC_BASE_URL', 'CLAUDE_CODE_OAUTH_TOKEN']);
  } finally {
    for (const n of names) { if (saved[n] === undefined) delete process.env[n]; else process.env[n] = saved[n]; }
  }
});

test('runnerSpawn does not mutate process.env', () => {
  const before = JSON.stringify(process.env);
  runnerSpawn({ ...BASE, debug: true, claudeBinDir: '/x' });
  assert.equal(JSON.stringify(process.env), before);
});

test('runnerSpawn without claudeBinDir leaves PATH untouched (dev: system claude)', () => {
  const s = runnerSpawn({ python: 'python3', port: 8787, token: 'tok', repoRoot: '/repo', sourceRoot: '/src' });
  assert.equal(s.env.PATH, process.env.PATH);
});

test('runnerSpawn with claudeBinDir prepends it to PATH (packaged: bundled claude)', () => {
  const s = runnerSpawn({
    python: 'python3', port: 8787, token: 'tok', repoRoot: '/repo', sourceRoot: '/src',
    claudeBinDir: '/Resources/claude-cli/bin',
  });
  const segs = s.env.PATH.split(':');
  assert.equal(segs[0], '/Resources/claude-cli/bin', s.env.PATH);
  for (const d of (process.env.PATH || '').split(':').filter(Boolean)) {
    assert.ok(segs.includes(d), `${d} missing from ${s.env.PATH}`);
  }
});

test('runnerSpawn requires all fields', () => {
  const base = { python: 'py', port: 1, token: 't', repoRoot: '/r', sourceRoot: '/s' };
  for (const k of Object.keys(base)) {
    const bad = { ...base };
    delete bad[k];
    assert.throws(() => runnerSpawn(bad), TypeError, `missing ${k} should throw`);
  }
});

test('debug=false leaves VARIC_DEBUG unset', () => {
  const prev = process.env.VARIC_DEBUG;
  delete process.env.VARIC_DEBUG;
  try {
    assert.equal(runnerSpawn(BASE).env.VARIC_DEBUG, undefined);
  } finally {
    if (prev !== undefined) process.env.VARIC_DEBUG = prev;
  }
});

test('runnerSpawn debug=true sets VARIC_DEBUG=1', () => {
  const r = runnerSpawn({ python: 'py', port: 1, token: 't', repoRoot: '/r', sourceRoot: '/s', debug: true });
  assert.equal(r.env.VARIC_DEBUG, '1');
});

// ─── resolveUserPath ────────────────────────────────────────────────────────

test('resolveUserPath: darwin parses the login-shell PATH via the marker (no real shell)', () => {
  const calls = [];
  const execFileSync = (shell, args) => {
    calls.push({ shell, args });
    // login banner noise + the marker line the child echoes
    return 'Last login: whenever\n__VARIC_PATH__:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin\n';
  };
  const segs = resolveUserPath({ shell: '/bin/zsh', execFileSync, platform: 'darwin' });
  assert.deepEqual(segs, ['/opt/homebrew/bin', '/usr/local/bin', '/usr/bin', '/bin']);
  assert.equal(calls.length, 1);
  assert.equal(calls[0].shell, '/bin/zsh');
  assert.deepEqual(calls[0].args, ['-lic', 'echo __VARIC_PATH__:"$PATH"']);
});

test('resolveUserPath: shell throwing falls back to common dirs + newest nvm', () => {
  const execFileSync = () => { throw new Error('shell exploded'); };
  const fsFake = {
    readdirSync: (p) => {
      assert.ok(p.endsWith('/.nvm/versions/node'));
      return ['v18.20.0', 'v20.11.1', 'v20.9.0', 'not-a-version'];
    },
  };
  const segs = resolveUserPath({
    shell: '/bin/zsh', execFileSync, platform: 'darwin', homedir: '/Users/x', fs: fsFake,
  });
  assert.deepEqual(segs, [
    '/opt/homebrew/bin', '/usr/local/bin', '/Users/x/.local/bin',
    '/Users/x/.nvm/versions/node/v20.11.1/bin',
  ]);
});

test('resolveUserPath: non-darwin skips the shell and uses the fallback (no nvm dir)', () => {
  let spawned = false;
  const execFileSync = () => { spawned = true; return 'x'; };
  const fsFake = { readdirSync: () => { throw new Error('ENOENT'); } };
  const segs = resolveUserPath({
    shell: '/bin/bash', execFileSync, platform: 'linux', homedir: '/home/y', fs: fsFake,
  });
  assert.equal(spawned, false, 'must not spawn the shell off darwin');
  assert.deepEqual(segs, ['/opt/homebrew/bin', '/usr/local/bin', '/home/y/.local/bin']);
});

test('resolveUserPath: no deps returns the static fallback, never throws', () => {
  assert.deepEqual(resolveUserPath(), ['/opt/homebrew/bin', '/usr/local/bin']);
  assert.deepEqual(resolveUserPath({}), ['/opt/homebrew/bin', '/usr/local/bin']);
});

// ─── mergePath ──────────────────────────────────────────────────────────────

test('mergePath: prepend then existing then append, first occurrence wins', () => {
  const out = mergePath(['/a', '/b'], '/b:/c:/usr/bin', ['/c', '/d']);
  assert.equal(out, '/a:/b:/c:/usr/bin:/d');
});

test('mergePath: a Windows PATH splits on ";" and keeps every C:\\ dir whole', () => {
  const out = mergePath(['C:\\bin'], 'C:\\Windows;C:\\Users\\n\\AppData\\Roaming\\npm;C:\\Windows', [], ';');
  assert.equal(out, 'C:\\bin;C:\\Windows;C:\\Users\\n\\AppData\\Roaming\\npm');
});

test('mergePath: drops empties and tolerates undefined args', () => {
  assert.equal(mergePath(undefined, '/usr/bin::/bin:', undefined), '/usr/bin:/bin');
  assert.equal(mergePath(['/x'], '', ['/x']), '/x');
  assert.equal(mergePath(undefined, undefined, undefined), '');
});

// ─── childPath ──────────────────────────────────────────────────────────────

test('childPath: claudeBinDir stays first, user PATH appended, deduped', () => {
  const execFileSync = () => '__VARIC_PATH__:/opt/homebrew/bin:/usr/bin\n';
  const out = childPath({
    existingPath: '/usr/bin:/bin',
    claudeBinDir: '/Resources/claude-cli/bin',
    userPathDeps: { shell: '/bin/zsh', execFileSync, platform: 'darwin' },
  });
  assert.ok(out.startsWith('/Resources/claude-cli/bin:'), out);
  const segs = out.split(':');
  assert.equal(segs.indexOf('/Resources/claude-cli/bin'), 0);
  // /opt/homebrew/bin (from the user PATH) must be present and appended after the existing PATH
  assert.ok(segs.includes('/opt/homebrew/bin'), out);
  // no dir appears twice
  assert.equal(new Set(segs).size, segs.length, out);
});

// ─── spawn wiring: userPathDeps appends the user PATH ────────────────────────

test('runnerSpawn with userPathDeps appends the login-shell PATH after existing PATH', () => {
  const execFileSync = () => '__VARIC_PATH__:/opt/homebrew/bin:/Users/x/.nvm/versions/node/v20.11.1/bin\n';
  const s = runnerSpawn({
    python: 'py', port: 1, token: 't', repoRoot: '/r', sourceRoot: '/s',
    userPathDeps: { shell: '/bin/zsh', execFileSync, platform: 'darwin' },
  });
  const segs = s.env.PATH.split(':');
  assert.ok(segs.includes('/opt/homebrew/bin'), s.env.PATH);
  assert.ok(segs.includes('/Users/x/.nvm/versions/node/v20.11.1/bin'), s.env.PATH);
});

test('runnerSpawn: claudeBinDir wins over a system claude that appears in the user PATH', () => {
  // user PATH contains /opt/homebrew/bin/claude's dir; bundled dir must still be first
  const execFileSync = () => '__VARIC_PATH__:/opt/homebrew/bin:/usr/bin\n';
  const s = runnerSpawn({
    ...BASE,
    claudeBinDir: '/Resources/claude-cli/bin',
    userPathDeps: { shell: '/bin/zsh', execFileSync, platform: 'darwin' },
  });
  assert.equal(s.env.PATH.split(':')[0], '/Resources/claude-cli/bin');
});

test('spawn without userPathDeps or claudeBinDir still leaves PATH untouched', () => {
  assert.equal(runnerSpawn(BASE).env.PATH, process.env.PATH);
});

// ─── adversarial PATH-helper probes (bughunter) ──────────────────────────────
// These target the packaged-desktop PATH-merge fix: the bundled claudeBinDir must
// survive dedup as the FIRST segment (security-critical: bundled claude must beat
// any system claude), the login-shell parse must survive banner noise, and a broken
// shell must degrade to the static fallback instead of throwing.

test('childPath: empty existing PATH still yields claudeBinDir first + user segs', () => {
  // Packaged app can boot with an empty/near-empty PATH; the merge must not produce
  // a leading empty segment and claudeBinDir must remain index 0.
  const execFileSync = () => '__VARIC_PATH__:/opt/homebrew/bin:/usr/bin\n';
  const out = childPath({
    existingPath: '',
    claudeBinDir: '/Res/claude/bin',
    userPathDeps: { shell: '/bin/zsh', execFileSync, platform: 'darwin' },
  });
  const segs = out.split(':');
  assert.equal(segs[0], '/Res/claude/bin', out);
  assert.ok(!segs.includes(''), `no empty segment allowed: ${out}`);
  assert.ok(segs.includes('/opt/homebrew/bin'), out);
});

test('mergePath: duplicate segments in the host PATH collapse to one (order-preserving)', () => {
  const out = mergePath([], '/usr/bin:/opt/homebrew/bin:/usr/bin:/opt/homebrew/bin:/bin', []);
  assert.equal(out, '/usr/bin:/opt/homebrew/bin:/bin');
});

test('childPath: claudeBinDir stays FIRST even when it is duplicated inside the host PATH', () => {
  // Regression guard: a system claude dir already on PATH must not let dedup demote
  // the bundled dir out of position 0.
  const out = childPath({
    existingPath: '/usr/bin:/Res/claude/bin:/bin',
    claudeBinDir: '/Res/claude/bin',
    userPathDeps: {},
  });
  const segs = out.split(':');
  assert.equal(segs[0], '/Res/claude/bin', out);
  // it must appear exactly once (deduped from its later host-PATH occurrence)
  assert.equal(segs.filter((s) => s === '/Res/claude/bin').length, 1, out);
});

test('resolveUserPath: a login banner printed BEFORE the marker does not corrupt the value', () => {
  // zsh -lic can print "Last login…" / MOTD / p10k noise before our echo. The marker +
  // lastIndexOf must still recover exactly the PATH the child printed.
  const noisy = [
    'Last login: Tue on ttys001',
    'powerlevel10k banner ⚡',
    '__VARIC_PATH__:/opt/homebrew/bin:/usr/local/bin:/usr/bin',
    'some trailing MOTD footer',
  ].join('\n') + '\n';
  const segs = resolveUserPath({ shell: '/bin/zsh', execFileSync: () => noisy, platform: 'darwin' });
  assert.deepEqual(segs, ['/opt/homebrew/bin', '/usr/local/bin', '/usr/bin']);
});

test('resolveUserPath: CRLF line endings from the shell are trimmed off the value', () => {
  const crlf = 'banner\r\n__VARIC_PATH__:/opt/homebrew/bin:/usr/bin\r\n';
  const segs = resolveUserPath({ shell: '/bin/zsh', execFileSync: () => crlf, platform: 'darwin' });
  assert.deepEqual(segs, ['/opt/homebrew/bin', '/usr/bin'], 'trailing \\r must not survive');
});

test('resolveUserPath: marker present but empty PATH after it => static fallback (no empty segs)', () => {
  // `echo __VARIC_PATH__:"$PATH"` with an empty $PATH prints just the marker. segs.length===0
  // must fall through to the fallback, never return [] and never inject an empty dir.
  const segs = resolveUserPath({ shell: '/bin/zsh', execFileSync: () => '__VARIC_PATH__:\n', platform: 'darwin' });
  assert.deepEqual(segs, ['/opt/homebrew/bin', '/usr/local/bin']);
});

test('resolveUserPath: shell throwing on darwin falls back to homebrew + newest nvm', () => {
  const fsFake = { readdirSync: () => ['v18.20.4', 'v20.11.1', 'v20.9.0', 'v8.17.0', 'garbage'] };
  const segs = resolveUserPath({
    shell: '/bin/zsh', platform: 'darwin', homedir: '/Users/z', fs: fsFake,
    execFileSync: () => { const e = new Error('spawn ETIMEDOUT'); e.code = 'ETIMEDOUT'; throw e; },
  });
  assert.deepEqual(segs, [
    '/opt/homebrew/bin', '/usr/local/bin', '/Users/z/.local/bin',
    '/Users/z/.nvm/versions/node/v20.11.1/bin',
  ], 'must pick v20.11.1 (numeric semver sort, not lexical v20.9.0)');
});

test('resolveUserPath: darwin with a shell but execFileSync missing falls through (no throw)', () => {
  // Guards the `shell && execFileSync` guard: a partially-populated deps object must not
  // crash — it degrades to the static fallback.
  const segs = resolveUserPath({ shell: '/bin/zsh', platform: 'darwin' });
  assert.deepEqual(segs, ['/opt/homebrew/bin', '/usr/local/bin']);
});

test('resolveUserPath: non-darwin never spawns the shell (uses fallback only)', () => {
  let spawned = false;
  const segs = resolveUserPath({
    shell: '/bin/bash', platform: 'linux', homedir: '/home/l',
    execFileSync: () => { spawned = true; return '__VARIC_PATH__:/should/not/be/used\n'; },
    fs: { readdirSync: () => { throw new Error('ENOENT'); } },
  });
  assert.equal(spawned, false, 'must not run the login shell off darwin');
  assert.deepEqual(segs, ['/opt/homebrew/bin', '/usr/local/bin', '/home/l/.local/bin']);
  assert.ok(!segs.includes('/should/not/be/used'), 'shell output must be ignored off darwin');
});

// KNOWN, ACCEPTED-RISK hazard (reported to the team — NOT fixed here): the parser uses
// lastIndexOf(marker). If the user's real $PATH itself contains the literal marker string
// "__VARIC_PATH__:" as part of a directory name, lastIndexOf latches the LATER occurrence
// and truncates the recovered PATH. This test PINS the current behavior so a future robustness
// fix (e.g. a per-invocation random nonce, or a line-anchored marker) is a conscious change,
// not a silent one. The collision is astronomically unlikely in practice (LOW severity).
test('resolveUserPath: [known hazard] a $PATH dir literally containing the marker truncates the value', () => {
  const evil = '__VARIC_PATH__:/opt/homebrew/bin:/usr/bin:/a__VARIC_PATH__:/usr/local/bin\n';
  const segs = resolveUserPath({ shell: '/bin/zsh', execFileSync: () => evil, platform: 'darwin' });
  // Current behavior: lastIndexOf latches the later marker; only the tail survives.
  assert.deepEqual(segs, ['/usr/local/bin'],
    'DOCUMENTS the lastIndexOf collision hazard — change this test only alongside a deliberate fix');
});
