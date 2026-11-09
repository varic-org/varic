const { test } = require('node:test');
const assert = require('node:assert');
const path = require('node:path');
const fs = require('node:fs');
const os = require('node:os');
const { isGitRepo, defaultBranch, initRepo } = require('../lib/gitcheck');

function stub(map) {
  // map: key 'cmd args...' -> stdout string OR Error to throw
  return (args, _cwd) => {
    const key = args.join(' ');
    const v = map[key];
    if (v instanceof Error) throw v;
    if (v === undefined) throw new Error(`unexpected git ${key}`);
    return v;
  };
}

const SYMREF = 'symbolic-ref --short refs/remotes/origin/HEAD';
const LSREMOTE = 'ls-remote --symref origin HEAD';
const SHOWREF_MASTER = 'show-ref --verify --quiet refs/heads/master';
const SHOWREF_MAIN = 'show-ref --verify --quiet refs/heads/main';
const HEAD = 'rev-parse --abbrev-ref HEAD';

test('isGitRepo true when rev-parse says true', () => {
  assert.equal(isGitRepo('/x', stub({ 'rev-parse --is-inside-work-tree': 'true' })), true);
});

test('isGitRepo false on non-true output', () => {
  assert.equal(isGitRepo('/x', stub({ 'rev-parse --is-inside-work-tree': 'false' })), false);
});

test('isGitRepo false (never throws) when git fails', () => {
  assert.equal(isGitRepo('/x', stub({ 'rev-parse --is-inside-work-tree': new Error('not a repo') })), false);
});

test('(a) defaultBranch prefers local origin/HEAD', () => {
  const r = stub({ [SYMREF]: 'origin/main' });
  assert.equal(defaultBranch('/x', r), 'main');
});

test('(b) defaultBranch queries remote ls-remote --symref when no local origin/HEAD', () => {
  const r = stub({
    [SYMREF]: new Error('no origin/HEAD'),
    [LSREMOTE]: 'ref: refs/heads/master\tHEAD\ndeadbeef\tHEAD',
  });
  assert.equal(defaultBranch('/x', r), 'master');
});

test('(c) defaultBranch picks master via existence check when it exists', () => {
  const r = stub({
    [SYMREF]: new Error('x'),
    [LSREMOTE]: new Error('offline'),
    [SHOWREF_MASTER]: '', // show-ref exits 0 (empty stdout) when the ref exists
  });
  assert.equal(defaultBranch('/x', r), 'master');
});

test('(c) defaultBranch falls to main when master does not exist', () => {
  const r = stub({
    [SYMREF]: new Error('x'),
    [LSREMOTE]: new Error('offline'),
    [SHOWREF_MASTER]: new Error('not a ref'),
    [SHOWREF_MAIN]: '',
  });
  assert.equal(defaultBranch('/x', r), 'main');
});

test('(d) defaultBranch falls back to current branch when nothing else resolves', () => {
  const r = stub({
    [SYMREF]: new Error('x'),
    [LSREMOTE]: new Error('offline'),
    [SHOWREF_MASTER]: new Error('no master'),
    [SHOWREF_MAIN]: new Error('no main'),
    [HEAD]: 'develop',
  });
  assert.equal(defaultBranch('/x', r), 'develop');
});

test('(e) defaultBranch returns null when detached and nothing resolves (FAIL LOUD signal)', () => {
  const r = stub({
    [SYMREF]: new Error('x'),
    [LSREMOTE]: new Error('offline'),
    [SHOWREF_MASTER]: new Error('no master'),
    [SHOWREF_MAIN]: new Error('no main'),
    [HEAD]: 'HEAD', // detached
  });
  assert.equal(defaultBranch('/x', r), null);
});

test('(e) defaultBranch returns null when every git command fails', () => {
  const r = stub({
    [SYMREF]: new Error('x'),
    [LSREMOTE]: new Error('y'),
    [SHOWREF_MASTER]: new Error('z'),
    [SHOWREF_MAIN]: new Error('w'),
    [HEAD]: new Error('v'),
  });
  assert.equal(defaultBranch('/x', r), null);
});

// ── initRepo (stubbed runner — see gitcheck_integration.test.js for real git) ──
const TOPLEVEL = 'rev-parse --show-toplevel';
const VERIFY_HEAD = 'rev-parse --verify --quiet HEAD';
const INIT = 'init';
const CFG_NAME = 'config --get user.name';
const CFG_EMAIL = 'config --get user.email';
// Hooks and gpg signing are forced OFF: ambient user config must not be able to
// fail the one commit that keeps HEAD from being unborn.
const HARDEN = '-c core.hooksPath=/dev/null -c commit.gpgsign=false';
const TAIL = 'commit --allow-empty --no-verify -m Initial commit';
const COMMIT = `${HARDEN} ${TAIL}`;
const COMMIT_AS_VARIC =
  `${HARDEN} -c user.name=varic -c user.email=noreply@varic.ai ${TAIL}`;

// `dir` must EXIST on disk: classifyInitError stats it to tell a missing git binary
// apart from a missing cwd (both are ENOENT out of spawnSync).
const DIR = __dirname;
const PARENT = path.dirname(__dirname);

// Folder that is neither a repo nor inside one — the state the offer card renders in.
const CLEAN = { [TOPLEVEL]: new Error('not a repo') };

// Recording stub: same map semantics as `stub`, plus the ordered call log.
function recorder(map) {
  const calls = [];
  const inner = stub(map);
  const run = (args, cwd) => { calls.push(args.join(' ')); return inner(args, cwd); };
  return { run, calls };
}

test('initRepo inits and makes ONE empty commit, honouring the user identity', () => {
  const { run, calls } = recorder({
    ...CLEAN,
    [INIT]: 'Initialized empty Git repository',
    [CFG_NAME]: 'Ada Lovelace',
    [CFG_EMAIL]: 'ada@example.com',
    [COMMIT]: '[main (root-commit) deadbee] Initial commit',
  });
  assert.deepEqual(initRepo(DIR, run), { ok: true });
  // No -c identity override when the user has their own, and nothing is staged.
  assert.deepEqual(calls, [TOPLEVEL, INIT, CFG_NAME, CFG_EMAIL, COMMIT]);
});

test('initRepo forces hooks + gpg signing off on the commit', () => {
  const { run, calls } = recorder({
    ...CLEAN, [INIT]: '', [CFG_NAME]: 'Ada', [CFG_EMAIL]: 'ada@example.com', [COMMIT]: 'ok',
  });
  initRepo(DIR, run);
  const commit = calls.find((c) => c.includes('commit --allow-empty'));
  assert.ok(commit.startsWith('-c core.hooksPath=/dev/null -c commit.gpgsign=false'));
  assert.ok(commit.includes('--no-verify'));
});

test('initRepo supplies ONLY the missing identity half (name set, email unset)', () => {
  const { run, calls } = recorder({
    ...CLEAN,
    [INIT]: '',
    [CFG_NAME]: 'Ada Lovelace',
    [CFG_EMAIL]: '',
    [`${HARDEN} -c user.email=noreply@varic.ai ${TAIL}`]: 'ok',
  });
  assert.deepEqual(initRepo(DIR, run), { ok: true });
  const commit = calls[calls.length - 1];
  assert.ok(commit.includes('-c user.email=noreply@varic.ai'));
  assert.ok(!commit.includes('user.name=varic'));   // the user keeps their own name
});

test('initRepo supplies ONLY the missing identity half (email set, name unset)', () => {
  const { run, calls } = recorder({
    ...CLEAN,
    [INIT]: '',
    [CFG_NAME]: new Error('exit 1'),
    [CFG_EMAIL]: 'ada@example.com',
    [`${HARDEN} -c user.name=varic ${TAIL}`]: 'ok',
  });
  assert.deepEqual(initRepo(DIR, run), { ok: true });
  assert.ok(!calls[calls.length - 1].includes('user.email=noreply'));
});

test('initRepo supplies BOTH halves when git has no identity at all', () => {
  const { run } = recorder({
    ...CLEAN,
    [INIT]: '',
    [CFG_NAME]: new Error('exit 1'),
    [CFG_EMAIL]: new Error('exit 1'),
    [COMMIT_AS_VARIC]: 'ok',
  });
  assert.deepEqual(initRepo(DIR, run), { ok: true });
});

test('initRepo refuses a folder that is already a COMMITTED git repo', () => {
  const { run, calls } = recorder({ [TOPLEVEL]: DIR, [VERIFY_HEAD]: 'deadbeef' });
  assert.deepEqual(initRepo(DIR, run), {
    ok: false,
    error: 'That folder is already a git repo.',
  });
  assert.deepEqual(calls, [TOPLEVEL, VERIFY_HEAD]);   // bailed before touching anything
});

// The recovery path for a repo stranded at unborn HEAD (finding 1): re-running must
// FINISH it, not refuse it, or "Try again" is dead and the user needs `rm -rf .git`.
test('initRepo FINISHES an existing repo stuck at unborn HEAD (no re-init)', () => {
  const { run, calls } = recorder({
    [TOPLEVEL]: DIR,
    [VERIFY_HEAD]: new Error('needed a single revision'),
    [CFG_NAME]: 'Ada',
    [CFG_EMAIL]: 'ada@example.com',
    [COMMIT]: 'ok',
  });
  assert.deepEqual(initRepo(DIR, run), { ok: true });
  assert.ok(!calls.includes(INIT));   // the repo already exists — only the commit is missing
});

// Real git reports --is-inside-work-tree TRUE for every subdirectory of a repo, so
// nesting MUST be derived from the toplevel or this message never reaches the user.
test('initRepo refuses a folder INSIDE another repo, before running init', () => {
  const { run, calls } = recorder({ [TOPLEVEL]: PARENT });
  assert.deepEqual(initRepo(DIR, run), {
    ok: false,
    error: 'That folder is already inside another git repo — pick its root instead.',
  });
  assert.deepEqual(calls, [TOPLEVEL]);   // no HEAD probe, no init
});

test('initRepo treats a symlinked/unnormalized toplevel as the SAME dir, not nested', () => {
  const { run } = recorder({
    [TOPLEVEL]: `${DIR}/`,
    [VERIFY_HEAD]: 'deadbeef',
  });
  assert.deepEqual(initRepo(`${DIR}/.`, run), {
    ok: false,
    error: 'That folder is already a git repo.',   // NOT the nested message
  });
});

test('initRepo classifies a missing git binary (folder exists)', () => {
  const e = new Error('spawnSync git ENOENT');
  const { run } = recorder({ ...CLEAN, [INIT]: e });
  assert.deepEqual(initRepo(DIR, run), {
    ok: false,
    error: "git isn't available on this machine.",
  });
});

// Same ENOENT out of spawnSync, opposite cause: the folder was deleted/unmounted
// between pick and click. Blaming git would send the user on a wild goose chase.
test('initRepo reports a VANISHED folder instead of blaming git', () => {
  const e = new Error('spawnSync git ENOENT');
  const { run } = recorder({ ...CLEAN, [INIT]: e });
  assert.deepEqual(initRepo(path.join(DIR, 'no-such-folder-here'), run), {
    ok: false,
    error: 'That folder no longer exists.',
  });
});

test('initRepo reports a FILE path as not-a-folder instead of leaking ENOTDIR', () => {
  const e = new Error('spawnSync git ENOTDIR');
  const { run } = recorder({ ...CLEAN, [INIT]: e });
  assert.deepEqual(initRepo(__filename, run), {
    ok: false,
    error: "That path isn't a folder.",
  });
});

test('initRepo classifies a permission failure (from stderr)', () => {
  const e = new Error('Command failed');
  e.stderr = 'fatal: cannot mkdir /x/proj/.git: Permission denied';
  const { run } = recorder({ ...CLEAN, [INIT]: e });
  assert.deepEqual(initRepo(DIR, run), {
    ok: false,
    error: 'Permission denied for that folder.',
  });
});

test('initRepo falls back to the first stderr line for unclassified failures', () => {
  const e = new Error('Command failed with exit code 128');
  e.stderr = '\nfatal: unsafe repository at /x/proj\nsecond line\n';
  const { run } = recorder({ ...CLEAN, [INIT]: e });
  assert.deepEqual(initRepo(DIR, run), {
    ok: false,
    error: 'fatal: unsafe repository at /x/proj',
  });
});

test('initRepo truncates a runaway git error to 160 chars', () => {
  const e = new Error('Command failed');
  e.stderr = `fatal: ${'x'.repeat(400)}`;
  const { run } = recorder({ ...CLEAN, [INIT]: e });
  const res = initRepo(DIR, run);
  assert.equal(res.ok, false);
  assert.equal(res.error.length, 160);
});

test('initRepo surfaces a commit failure and ROLLS BACK the .git it created', () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'varic-gitcheck-'));
  // Stand in for what `git init` would have put on disk, so the rollback has
  // something real to remove.
  fs.mkdirSync(path.join(tmp, '.git'));
  const e = new Error('Command failed');
  e.stderr = 'fatal: unable to auto-detect email address';
  const { run } = recorder({
    ...CLEAN,
    [INIT]: '',
    [CFG_NAME]: 'Ada',
    [CFG_EMAIL]: 'ada@example.com',
    [COMMIT]: e,
  });
  try {
    assert.deepEqual(initRepo(tmp, run), {
      ok: false,
      error: 'fatal: unable to auto-detect email address',
    });
    assert.equal(fs.existsSync(path.join(tmp, '.git')), false, '.git must not survive');
  } finally {
    fs.rmSync(tmp, { recursive: true, force: true });
  }
});

test('initRepo does NOT delete a .git it did not create (unborn-HEAD recovery fails)', () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'varic-gitcheck-'));
  fs.mkdirSync(path.join(tmp, '.git'));
  const e = new Error('Command failed');
  e.stderr = 'fatal: still broken';
  const { run } = recorder({
    [TOPLEVEL]: tmp,
    [VERIFY_HEAD]: new Error('unborn'),
    [CFG_NAME]: 'Ada',
    [CFG_EMAIL]: 'ada@example.com',
    [COMMIT]: e,
  });
  try {
    assert.equal(initRepo(tmp, run).ok, false);
    assert.equal(fs.existsSync(path.join(tmp, '.git')), true, 'pre-existing .git is untouched');
  } finally {
    fs.rmSync(tmp, { recursive: true, force: true });
  }
});
