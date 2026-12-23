"""The name on an agent's commits where git has none to give.

A commit made with no `user.email` anywhere is signed with what git guesses from the machine
(its login and hostname). A run whose folder resolves no identity gets Varic's instead, in its
environment for that run only: no git config is written, and a folder (or machine) that names
its own identity keeps it.
"""

from __future__ import annotations

import os
import subprocess

NAME, EMAIL = 'Varic', 'varic@localhost'
ENV = {'GIT_AUTHOR_NAME': NAME, 'GIT_AUTHOR_EMAIL': EMAIL,
       'GIT_COMMITTER_NAME': NAME, 'GIT_COMMITTER_EMAIL': EMAIL}  # fmt: skip
_SAID = ('GIT_AUTHOR_EMAIL', 'GIT_COMMITTER_EMAIL', 'EMAIL')


def env(folder, seen=None, own_only=False) -> dict:
    """`ENV` when git resolves no `user.email` for `folder`, else {}. `seen`: the environment the
    run's git reads (its HOME decides which global config counts). `own_only`: only the
    repository's own config counts, as in a sandbox, whose HOME is empty."""
    seen = dict(os.environ if seen is None else seen)
    if not own_only and any(seen.get(k) for k in _SAID):
        return {}
    scope = ['--local'] if own_only else []
    try:
        got = subprocess.run(
            ['git', '-C', str(folder), 'config', *scope, '--get', 'user.email'],
            capture_output=True, text=True, timeout=10, stdin=subprocess.DEVNULL,
            env=seen,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )  # fmt: skip
    except (OSError, subprocess.SubprocessError):
        return {}
    return {} if got.returncode == 0 and got.stdout.strip() else dict(ENV)
