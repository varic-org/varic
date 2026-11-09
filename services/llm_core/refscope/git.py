"""The git plumbing: the read-only verb allowlist, the flags, and the two runners.

The family LEAF — it imports nothing from its siblings, so the three modules that
shell out to git cannot form a cycle through it.

`_GIT_TIMEOUT_S` travels WITH `_git_read` and not through the view, because it is
`_git_read`'s DEFAULT ARGUMENT: a default is evaluated at import time, when the
parent is still half built, so a view-routed read there would import the parent from
inside its own import.
"""

import subprocess

#: Verbs this module will run against a customer repo. All four are pure object-store reads:
#: no checkout, no index write, no ref write, no network. Deliberately its own list rather
#: than repo_git's `_REPO_SAFE_VERBS` — that set guards THAT module's promise about
#: worktree provisioning, and widening it for chat reads would blur two different guarantees.
#: A verb outside this set is a programming error, not a runtime condition.
_READ_ONLY_VERBS = frozenset({'rev-parse', 'ls-tree', 'cat-file', 'show', 'grep'})

#: Every read runs under these. NOT `repo_git._safety_flags()`: that one calls
#: `_hooks_dir()` / `_excludes_file()`, which CREATE directories and write a file under the
#: git scratch root on every invocation. A chat turn reading a file must not provision
#: anything, and the flags it drops (hooksPath, excludesFile, gpgsign) exist for checkout and
#: commit paths this module never takes. The two that matter here are kept: never trigger a gc
#: in someone else's repo, never start a fsmonitor daemon against their tree.
_GIT_FLAGS = ['-c', 'gc.auto=0', '-c', 'core.fsmonitor=false']

_GIT_TIMEOUT_S = 30


# ── git plumbing ─────────────────────────────────────────────────────────────
# BYTES, not text. `repo_git._git` runs with `text=True`, which decodes with the
# locale codec under `errors='strict'` — fine for `rev-parse` output, a live hazard for the
# payloads here, which are customer FILE CONTENT and grep hits in whatever encoding the repo
# happens to use. A UnicodeDecodeError there is a ValueError, which `_git`'s
# `except (OSError, SubprocessError)` does not catch, and on the cloud plane an escaping
# exception is a 500 for the user's whole turn. So: bytes out, decoded here with
# `errors='replace'`, at the one place that knows what the bytes are.


def _git_env():
    from . import host_git

    return host_git.git_env()


def _git_argv(repo_path, args):
    verb = next((a for a in args if not a.startswith('-')), '')
    if verb not in _READ_ONLY_VERBS:
        raise AssertionError(
            f'refscope: refusing to run `git {verb}` — only {sorted(_READ_ONLY_VERBS)} '
            f'are object-store reads'
        )
    return ['git', *_GIT_FLAGS, '-C', repo_path, *args]


def _git_read(repo_path, args, timeout=_GIT_TIMEOUT_S):
    """`(returncode, stdout_bytes, stderr_text)`. Never raises for a git-shaped failure."""
    argv = _git_argv(repo_path, args)
    try:
        proc = subprocess.run(argv, capture_output=True, env=_git_env(), timeout=timeout)
    except (OSError, subprocess.SubprocessError) as exc:  # git missing / timeout
        return 1, b'', repr(exc)
    return proc.returncode, proc.stdout or b'', (proc.stderr or b'').decode('utf-8', 'replace')
