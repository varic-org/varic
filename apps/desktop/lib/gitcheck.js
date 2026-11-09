// Pure git-repo validation. No Electron. The injected `runner(args, cwd)` returns
// trimmed stdout and throws on git failure — tests pass a stub; prod uses git.
const { execFileSync } = require('child_process');
const path = require('path');
const fs = require('fs');

function defaultRunner(args, cwd) {
  // stderr piped: a fall-through probe (no origin) is expected, not an error to print.
  return execFileSync('git', args, { cwd, encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'] }).trim();
}

function isGitRepo(dir, runner = defaultRunner) {
  try {
    return runner(['rev-parse', '--is-inside-work-tree'], dir) === 'true';
  } catch {
    return false;
  }
}

// Resolve the repo's default branch. Returns the branch name, or null when it
// genuinely can't be determined — callers MUST treat null as a LOUD failure and
// surface it to the user, NEVER silently assume 'main' (the silent-default bug
// that broke onboarding a `master` company repo — see docs/private/DOGFOOD_FINDINGS.md F1).
// Resolution order, first hit wins, each step falls through on git failure:
function defaultBranch(dir, runner = defaultRunner) {
  // a) local origin/HEAD — the clone's recorded default (often UNSET in a fresh clone).
  try {
    const ref = runner(['symbolic-ref', '--short', 'refs/remotes/origin/HEAD'], dir);
    const branch = ref.replace(/^origin\//, '');
    if (branch) return branch;
  } catch {
    // no local origin/HEAD — fall through
  }
  // b) authoritative remote query — ask the remote what HEAD points at. Works
  //    even when the clone never recorded origin/HEAD. Parse `ref: refs/heads/<x>`.
  try {
    const out = runner(['ls-remote', '--symref', 'origin', 'HEAD'], dir);
    const m = out.match(/ref:\s+refs\/heads\/(\S+)\s+HEAD/);
    if (m && m[1]) return m[1];
  } catch {
    // no remote / offline — fall through
  }
  // c) existence check — does a conventional default actually exist as a local branch?
  //    show-ref exits 0 (empty stdout) when it exists, non-zero (throws) when absent.
  for (const cand of ['master', 'main']) {
    try {
      runner(['show-ref', '--verify', '--quiet', `refs/heads/${cand}`], dir);
      return cand;
    } catch {
      // candidate doesn't exist — try the next
    }
  }
  // d) the currently checked-out branch (skip if detached).
  try {
    const cur = runner(['rev-parse', '--abbrev-ref', 'HEAD'], dir);
    if (cur && cur !== 'HEAD') return cur;
  } catch {
    // not a repo / detached — fall through
  }
  // e) genuinely undetermined — signal the caller to fail loud / prompt. No silent 'main'.
  return null;
}

// User-facing failure suffixes. The renderer prints "Couldn't initialize a git
// repo. " + one of these, so they must read as complete sentences on their own.
const ERR_NO_GIT = "git isn't available on this machine.";
const ERR_PERMISSION = 'Permission denied for that folder.';
const ERR_NESTED = 'That folder is already inside another git repo — pick its root instead.';
const ERR_ALREADY = 'That folder is already a git repo.';
const ERR_MISSING_DIR = 'That folder no longer exists.';
const ERR_NOT_A_DIR = "That path isn't a folder.";

function errorText(e) {
  const stderr = e && e.stderr ? String(e.stderr) : '';
  const message = e && e.message ? String(e.message) : String(e);
  return `${stderr}\n${message}`;
}

// `git` and the cwd BOTH surface as ENOENT out of execFileSync (spawnSync reports
// the missing cwd exactly like a missing binary), so "is git installed" can only be
// answered by looking at the folder — otherwise a folder deleted between pick and
// click reads as "git isn't available on this machine."
function classifyInitError(e, dir) {
  const text = errorText(e);
  if (/ENOENT|ENOTDIR|command not found|not recognized as/i.test(text)) {
    let st = null;
    try {
      st = fs.statSync(dir);
    } catch {
      return ERR_MISSING_DIR;
    }
    if (!st.isDirectory()) return ERR_NOT_A_DIR;
    if (/ENOTDIR/.test(text)) return ERR_NOT_A_DIR;
    return ERR_NO_GIT;
  }
  if (/EACCES|EPERM|permission denied/i.test(text)) return ERR_PERMISSION;
  const line = text.split('\n').map((s) => s.trim()).find(Boolean);
  return (line || 'Unknown git error.').slice(0, 160);
}

// Compare two paths as git means them: normalized, and resolved through symlinks
// where they exist (macOS /tmp → /private/tmp would otherwise read as "nested").
function canonical(p) {
  const resolved = path.resolve(p);
  try {
    return fs.realpathSync(resolved);
  } catch {
    return resolved;
  }
}

// The work tree root containing `dir`, or null when `dir` isn't in a repo at all.
function repoToplevel(dir, runner) {
  try {
    return runner(['rev-parse', '--show-toplevel'], dir) || null;
  } catch {
    return null;
  }
}

// True once HEAD resolves — i.e. the repo has at least one commit. `git init` alone
// leaves HEAD unborn, and that is the state we must never hand to add-project.
function hasCommits(dir, runner) {
  try {
    runner(['rev-parse', '--verify', '--quiet', 'HEAD'], dir);
    return true;
  } catch {
    return false;
  }
}

function gitConfig(dir, runner, key) {
  try {
    return runner(['config', '--get', key], dir);
  } catch {
    return '';
  }
}

// Supply ONLY the halves git is missing — a user with `user.name` set but no email
// keeps their name and gets just the placeholder address.
function identityArgs(dir, runner) {
  const args = [];
  if (!gitConfig(dir, runner, 'user.name')) args.push('-c', 'user.name=varic');
  if (!gitConfig(dir, runner, 'user.email')) args.push('-c', 'user.email=noreply@varic.ai');
  return args;
}

// The commit must not be hijackable by ambient user config. A global
// `core.hooksPath` (husky, corporate policy) with a failing pre-commit, or
// `commit.gpgsign=true` with no usable key, otherwise fails the ONLY commit and
// strands the repo with an unborn HEAD.
const COMMIT_HARDENING = ['-c', 'core.hooksPath=/dev/null', '-c', 'commit.gpgsign=false'];

function removeGitDir(dir) {
  try {
    fs.rmSync(path.join(dir, '.git'), { recursive: true, force: true });
  } catch {
    // best-effort rollback — the unborn-HEAD recovery path below covers the rest
  }
}

// Turn a plain folder into a git repo with ONE empty commit. The commit is
// load-bearing, not cosmetic: `git init` alone leaves HEAD unborn, which makes
// defaultBranch() return null and hard-fails add-project at the last click.
//
// ATOMIC: this either produces a committed repo or leaves the folder exactly as it
// found it. A `.git` we created is removed if the commit fails, and an existing
// repo stuck at unborn HEAD (wreckage of an older half-init, or of a rollback that
// couldn't delete) is FINISHED rather than refused, so the UI's "Try again" can
// actually recover instead of dead-ending on "already a git repo".
//
// Returns { ok: true } | { ok: false, error: <suffix from the list above> }.
function initRepo(dir, runner = defaultRunner) {
  // Nesting is checked FIRST and derived from the toplevel, not isGitRepo:
  // `rev-parse --is-inside-work-tree` is true for every subdirectory of a repo, so
  // testing it first would answer "already a git repo" to every nested folder and
  // bury the one message that tells the user what to do — pick the root.
  const top = repoToplevel(dir, runner);
  if (top && canonical(top) !== canonical(dir)) return { ok: false, error: ERR_NESTED };
  if (top && hasCommits(dir, runner)) return { ok: false, error: ERR_ALREADY };

  let created = false;
  if (!top) {
    try {
      runner(['init'], dir);
    } catch (e) {
      return { ok: false, error: classifyInitError(e, dir) };
    }
    created = true;
  }

  const args = [
    ...COMMIT_HARDENING,
    ...identityArgs(dir, runner),
    'commit', '--allow-empty', '--no-verify', '-m', 'Initial commit',
  ];
  try {
    runner(args, dir);
  } catch (e) {
    if (created) removeGitDir(dir);
    return { ok: false, error: classifyInitError(e, dir) };
  }
  return { ok: true };
}

module.exports = { isGitRepo, defaultBranch, initRepo, defaultRunner };
