"""Running git against a CUSTOMER's repository, safely — the primitive, with no opinion
about who is asking.

Lifted out of `preview_worktree.py` / `preview_wt_policy.py` / `preview_wt_paths.py`
unchanged in behaviour. It grew there because the preview mirror was the first thing that
had to touch someone else's checkout without leaving a mark, but two consumers outside
preview already depend on it and would break silently if it went with the feature:

  * `llm_core/refscope/git.py` — chat's `@file` reader, on BOTH planes. It reaches
    `git_env()` through a marked HOST HOOK, and that hook is LAZY, so nothing at import
    time would have caught the break: it surfaces as a 500 in the middle of a user's turn.
  * `refscope/changes.py` — the Changes pane. `diff` is in `_REPO_SAFE_VERBS`
    *because of it*, as the comment on that frozenset has said all along.

The headline promise is structural, not a convention: `_git_repo` asserts the verb is in
`_REPO_SAFE_VERBS` before anything runs, so a call site cannot forget. Every invocation
also carries `_safety_flags()`, so the customer's hooks never fire, our staging can never
pick up an artifact we injected, and we never start a daemon or a gc in their tree.

The scratch directory those flags point at is OURS and its location has never been part of
any promise — it used to sit under the preview mirror root purely because that was the
first caller. It now has its own, so the primitive outlives the feature.
"""

import logging
import os
import subprocess

_log = logging.getLogger('orchestrator.repo_git')

GIT_SCRATCH_ENV = 'VARIC_GIT_SCRATCH'

_GIT_TIMEOUT_S = 60  # every read/admin call

_ADD_TIMEOUT_S = 300  # a checkout of a large tree

# Fed to our own git calls via `-c core.excludesFile=…`. Same effect as writing the repo's
# shared exclude for anything WE run, with none of the blast radius on the customer's own
# `git status`. These are ignore patterns, so they can only ever hide an UNTRACKED file —
# a repo that commits one of these still shows a real change to it.
_EXCLUDE_PATTERNS = [
    'node_modules/',  # the borrowed/installed dependency tree
    'node_modules',  # no-slash twin: a trailing-slash pattern matches DIRECTORIES
    # only, never a SYMLINK — the exact bug fixed in
    # test_protect_worktree.py::test_node_modules_symlink_is_ignored
    '.varic-preview/',  # preview scratch (capture temp, boot logs) — reserved
    '.varic-nm-*/',  # in-flight / superseded dependency trees: a copy lands in a temp
    # SIBLING and is renamed into place (atomic on one volume), and a
    # stale tree is renamed aside before deletion, so a reader never
    # sees a half-copied node_modules. Both names live here for the
    # window in between.
    'CODEBASE_RULEBOOK.md',  # DB-rendered export the runner injects into worktrees
    '.claude/agents/domain-*.md',
    # THE LOCKFILE OUR OWN INSTALL WRITES. An `npm install` (not `npm ci` — a repo with no
    # lockfile has nothing to `ci` from) WRITES `package-lock.json` as its first act. In a
    # repo that does not commit one, that lands as an untracked file, a cleanliness check
    # refuses, and the tree reads as untrustworthy — on a correct edit, on the FIRST edit.
    'package-lock.json',
    'npm-shrinkwrap.json',
    'yarn.lock',
    'pnpm-lock.yaml',
    'bun.lockb',
]

# Verbs we are willing to run WITH `-C <customer repo>`. Everything else must run against a
# copy. `worktree` is the only mutating family in the list: add/remove/prune/list write
# `.git/worktrees/<name>/` administrivia and nothing else — no checkout, no index, no ref.
# `config` is deliberately ABSENT: `git config a.b c` is a write, so allowing the verb would
# put a hole in the guard for the sake of a read we never need.
# `diff` is here for the stream Changes pane (changes.py): comparing two committed
# revs (`base...head`) reads trees and nothing else — no checkout, no ref write, and with
# GIT_OPTIONAL_LOCKS=0 not even an index refresh. Widened deliberately rather than
# bypassing `_git_repo`, which is what the assertion below exists to force.
_REPO_SAFE_VERBS = frozenset(
    {
        'rev-parse',
        'status',
        'worktree',
        'for-each-ref',
        'ls-files',
        'cat-file',
        'diff',
    }
)

_git_runner = None  # test seam; see set_git_runner()


def scratch_root() -> str:
    """Our own directory for the files `_safety_flags()` points git at.

    Never the customer's tree and never a feature's store — this is the primitive's own
    state, and it must survive any one caller being deleted.
    """
    base = os.environ.get(GIT_SCRATCH_ENV) or os.path.expanduser('~/.varic/git-scratch')
    return os.path.abspath(base)


def set_git_runner(fn) -> None:
    """Swap the process that actually runs git, for a whole lifecycle. Pass None to restore.

    The seam and the global it rebinds live in THIS module together on purpose: a caller
    that re-exports `set_git_runner` mutates this module's state, which is the state `_git`
    below reads. Split them and a test would set a name nothing consults, and keep passing
    while pinning nothing.
    """
    global _git_runner
    _git_runner = fn


def _hooks_dir() -> str:
    """An empty directory used as `core.hooksPath` for every git call. `worktree add` runs
    the customer's `post-checkout` hook (husky/nvm/codegen) unless suppressed — verified in
    recon — and a `pre-commit` hook would reformat or hang a later commit."""
    d = os.path.join(scratch_root(), '.no-hooks')
    os.makedirs(d, exist_ok=True)
    return d


def _excludes_file() -> str:
    """The private ignore file fed to our own git calls via `-c core.excludesFile=…`.
    Rewritten only when the content actually changed."""
    p = os.path.join(scratch_root(), 'git-excludes')
    body = (
        '# varic: never stage artifacts varic itself injected\n'
        + '\n'.join(_EXCLUDE_PATTERNS)
        + '\n'
    )
    try:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        current = ''
        if os.path.isfile(p):
            with open(p) as f:
                current = f.read()
        if current != body:
            with open(p, 'w') as f:
                f.write(body)
    except OSError as exc:  # a read-only home: the index backstop still holds
        _log.warning('repo_git: could not write excludes file: %r', exc)
    return p


def git_env() -> dict:
    """The environment every git call runs under.

    - `GIT_LFS_SKIP_SMUDGE=1`: `worktree add` otherwise runs the LFS smudge filter and
      pulls blobs into the shared `.git/lfs` — bandwidth and minutes on the first copy.
    - `GIT_OPTIONAL_LOCKS=0`: a plain `git status` REFRESHES and rewrites the customer's
      index (changing its mtime). This flag makes our read-only calls genuinely read-only.
    - `GIT_TERMINAL_PROMPT=0`: never block on a credential/pinentry prompt.
    """
    return {
        **os.environ,
        'GIT_LFS_SKIP_SMUDGE': '1',
        'GIT_OPTIONAL_LOCKS': '0',
        'GIT_TERMINAL_PROMPT': '0',
        'NO_COLOR': '1',
    }


def _safety_flags() -> list:
    # Applied to EVERY invocation so no future call site can forget one:
    #   hooksPath    → the customer's hooks never run (recon: post-checkout fires otherwise)
    #   excludesFile → our staging/clean can never pick up an injected artifact, without
    #                  touching the customer-visible .git/info/exclude
    #   gpgsign      → a pinentry prompt would hang the orchestrator
    #   gc.auto      → never trigger a gc in someone else's repo as a side effect
    #   fsmonitor    → never start a daemon against the customer's tree
    return [
        '-c',
        f'core.hooksPath={_hooks_dir()}',
        '-c',
        f'core.excludesFile={_excludes_file()}',
        '-c',
        'commit.gpgsign=false',
        '-c',
        'gc.auto=0',
        '-c',
        'core.fsmonitor=false',
        '-c',
        'advice.detachedHead=false',
    ]


def default_git_runner(argv: list) -> subprocess.CompletedProcess:
    # Only the checkout (`worktree add`) can legitimately take minutes; everything else is
    # a registry read and must never hang the orchestrator.
    slow = 'worktree' in argv and 'add' in argv
    return subprocess.run(
        argv,
        capture_output=True,
        text=True,
        env=git_env(),
        timeout=_ADD_TIMEOUT_S if slow else _GIT_TIMEOUT_S,
    )


def _git(cwd: str, args: list) -> subprocess.CompletedProcess:
    argv = ['git'] + _safety_flags() + (['-C', cwd] if cwd else []) + list(args)
    try:
        return (_git_runner or default_git_runner)(argv)
    except (OSError, subprocess.SubprocessError) as exc:  # git missing / timeout
        return subprocess.CompletedProcess(argv, 1, '', repr(exc))


def _git_repo(repo: str, args: list) -> subprocess.CompletedProcess:
    """Run git against the CUSTOMER's repo. Structural guard for the headline promise:
    only the read-only allowlist plus `worktree` admin may ever run here. A verb outside
    it is a programming error, not a runtime condition — hence the assertion."""
    verb = next((a for a in args if not a.startswith('-')), '')
    if verb not in _REPO_SAFE_VERBS:
        raise AssertionError(
            f'repo_git: refusing to run `git {verb}` on the customer repo — '
            f'only {sorted(_REPO_SAFE_VERBS)} are allowed there'
        )
    return _git(repo, args)


def _sanitize(text: str) -> str:
    """One-line, capped git stderr for a user-facing note."""
    return ' '.join((text or '').split())[:300]
