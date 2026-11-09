// Integration tests: REAL git, real temp dirs, isolated HOME.
//
// The stub tests next door can't see disk, which is exactly how a commit failure
// leaving a bricked unborn-HEAD repo slipped through review. These drive the actual
// binary so on-disk state is observable. Skipped cleanly when git is unavailable.
const { test } = require('node:test');
const assert = require('node:assert');
const path = require('node:path');
const fs = require('node:fs');
const os = require('node:os');
const { execFileSync } = require('node:child_process');
const { isGitRepo, defaultBranch, initRepo } = require('../lib/gitcheck');

function gitAvailable() {
  try {
    execFileSync('git', ['--version'], { stdio: 'ignore' });
    return true;
  } catch {
    return false;
  }
}

const SKIP = gitAvailable() ? false : 'git is not installed';

// A sandbox with its own HOME/XDG so the developer's ~/.gitconfig (identity, hooks,
// gpg, init.defaultBranch) can't reach in and make results machine-dependent.
function sandbox(t, env = {}) {
  const root = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), 'varic-git-it-')));
  const home = path.join(root, 'home');
  const work = path.join(root, 'work');
  fs.mkdirSync(home);
  fs.mkdirSync(work);
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));

  const gitEnv = {
    PATH: process.env.PATH,
    HOME: home,
    XDG_CONFIG_HOME: path.join(home, '.config'),
    GIT_CONFIG_NOSYSTEM: '1',
    ...env,
  };
  const runner = (args, cwd) =>
    execFileSync('git', args, { cwd, encoding: 'utf8', env: gitEnv }).trim();
  return { root, home, work, runner };
}

test('initRepo produces a repo whose default branch RESOLVES (the add-project gate)', { skip: SKIP }, (t) => {
  const { work, runner } = sandbox(t);
  assert.deepEqual(initRepo(work, runner), { ok: true });
  assert.equal(isGitRepo(work, runner), true);
  // The whole point of --allow-empty: a bare `git init` leaves HEAD unborn and this
  // returns null, which hard-fails the create at the last click of the wizard.
  assert.notEqual(defaultBranch(work, runner), null);
  assert.equal(runner(['rev-list', '--count', 'HEAD'], work), '1');
  // Nothing staged, nothing committed but the empty tree.
  assert.equal(runner(['show', '--name-only', '--format=', 'HEAD'], work), '');
});

test('initRepo honours init.defaultBranch (trunk resolves, no silent main)', { skip: SKIP }, (t) => {
  const { home, work, runner } = sandbox(t);
  fs.writeFileSync(path.join(home, '.gitconfig'), '[init]\n\tdefaultBranch = trunk\n');
  assert.deepEqual(initRepo(work, runner), { ok: true });
  assert.equal(defaultBranch(work, runner), 'trunk');
});

test('initRepo uses the varic identity only when the user has none', { skip: SKIP }, (t) => {
  const { work, runner } = sandbox(t);
  assert.deepEqual(initRepo(work, runner), { ok: true });
  assert.equal(runner(['log', '-1', '--format=%an <%ae>'], work), 'varic <noreply@varic.ai>');
});

test('initRepo keeps a configured user identity', { skip: SKIP }, (t) => {
  const { home, work, runner } = sandbox(t);
  fs.writeFileSync(
    path.join(home, '.gitconfig'),
    '[user]\n\tname = Ada Lovelace\n\temail = ada@example.com\n',
  );
  assert.deepEqual(initRepo(work, runner), { ok: true });
  assert.equal(runner(['log', '-1', '--format=%an <%ae>'], work), 'Ada Lovelace <ada@example.com>');
});

test('initRepo fills in only the missing half of a partial identity', { skip: SKIP }, (t) => {
  const { home, work, runner } = sandbox(t);
  fs.writeFileSync(path.join(home, '.gitconfig'), '[user]\n\tname = Ada Lovelace\n');
  assert.deepEqual(initRepo(work, runner), { ok: true });
  assert.equal(runner(['log', '-1', '--format=%an <%ae>'], work), 'Ada Lovelace <noreply@varic.ai>');
});

// FINDING 1 — the blocker. A global hooksPath with a failing pre-commit used to
// fail the commit and leave a repo at unborn HEAD: isGitRepo true, defaultBranch
// null, "Try again" refused as "already a git repo", no in-app recovery.
test('a hostile global core.hooksPath cannot fail the commit', { skip: SKIP }, (t) => {
  const { home, work, runner } = sandbox(t);
  const hooks = path.join(home, 'hooks');
  fs.mkdirSync(hooks);
  const hook = path.join(hooks, 'pre-commit');
  fs.writeFileSync(hook, '#!/bin/sh\necho "policy: refused" >&2\nexit 1\n');
  fs.chmodSync(hook, 0o755);
  fs.writeFileSync(path.join(home, '.gitconfig'), `[core]\n\thooksPath = ${hooks}\n`);

  assert.deepEqual(initRepo(work, runner), { ok: true });
  assert.notEqual(defaultBranch(work, runner), null);
});

test('an unusable commit.gpgsign cannot fail the commit', { skip: SKIP }, (t) => {
  const { home, work, runner } = sandbox(t);
  fs.writeFileSync(
    path.join(home, '.gitconfig'),
    '[commit]\n\tgpgsign = true\n[user]\n\tsigningkey = DEADBEEFNOTAKEY\n',
  );
  assert.deepEqual(initRepo(work, runner), { ok: true });
  assert.notEqual(defaultBranch(work, runner), null);
});

// Belt-and-braces for finding 1: even if a commit DOES fail, the folder must come
// back unchanged rather than becoming a repo nothing can fix from inside the app.
test('a failed commit leaves NO .git behind (atomic rollback)', { skip: SKIP }, (t) => {
  const { work, runner } = sandbox(t);
  // Fail the commit itself, past every hardening flag.
  const hostile = (args, cwd) =>
    args.includes('commit') ? runner(['commit', '--bogus-flag'], cwd) : runner(args, cwd);

  const res = initRepo(work, hostile);
  assert.equal(res.ok, false);
  assert.equal(fs.existsSync(path.join(work, '.git')), false);
  assert.equal(isGitRepo(work, runner), false);
  // …and the folder is pickable again: a clean retry succeeds.
  assert.deepEqual(initRepo(work, runner), { ok: true });
  assert.notEqual(defaultBranch(work, runner), null);
});

// The other half of the finding-1 fix: if a repo IS somehow stranded at unborn HEAD
// (older build, rollback that couldn't delete), re-running must finish it.
test('initRepo RECOVERS a repo stranded at unborn HEAD', { skip: SKIP }, (t) => {
  const { work, runner } = sandbox(t);
  runner(['init'], work);                                  // unborn HEAD, exactly the bricked state
  assert.equal(isGitRepo(work, runner), true);
  assert.equal(defaultBranch(work, runner), null);         // would hard-fail add-project

  assert.deepEqual(initRepo(work, runner), { ok: true });  // NOT "already a git repo"
  assert.notEqual(defaultBranch(work, runner), null);
});

test('initRepo refuses a repo that already has commits', { skip: SKIP }, (t) => {
  const { work, runner } = sandbox(t);
  assert.deepEqual(initRepo(work, runner), { ok: true });
  assert.deepEqual(initRepo(work, runner), {
    ok: false,
    error: 'That folder is already a git repo.',
  });
  assert.equal(runner(['rev-list', '--count', 'HEAD'], work), '1');   // no second commit
});

// FINDING 4 — real git says --is-inside-work-tree TRUE for a subdirectory, so the
// old ordering answered "already a git repo" and buried the actionable message.
test('a real subdirectory of a repo gets "pick its root instead"', { skip: SKIP }, (t) => {
  const { work, runner } = sandbox(t);
  assert.deepEqual(initRepo(work, runner), { ok: true });
  const sub = path.join(work, 'packages', 'thing');
  fs.mkdirSync(sub, { recursive: true });

  assert.equal(isGitRepo(sub, runner), true);              // why the old guard never fired
  assert.deepEqual(initRepo(sub, runner), {
    ok: false,
    error: 'That folder is already inside another git repo — pick its root instead.',
  });
  assert.equal(fs.existsSync(path.join(sub, '.git')), false);
});

test('initRepo reports a vanished folder rather than blaming git', { skip: SKIP }, (t) => {
  const { root, runner } = sandbox(t);
  assert.deepEqual(initRepo(path.join(root, 'gone'), runner), {
    ok: false,
    error: 'That folder no longer exists.',
  });
});

test('initRepo reports a file path as not-a-folder', { skip: SKIP }, (t) => {
  const { root, runner } = sandbox(t);
  const file = path.join(root, 'a-file.txt');
  fs.writeFileSync(file, 'hi');
  assert.deepEqual(initRepo(file, runner), { ok: false, error: "That path isn't a folder." });
});
