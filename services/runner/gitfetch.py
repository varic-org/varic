"""Fetching from GitHub with the project's own token.

A worker has no GitHub login of its own, so on a repository that asks for one a plain
`git fetch` answers nothing: a branch that exists reads as missing, and a stale ref reads as current.

A sibling of `main` (see `main._seam_module`): names from main are reached as `main.<name>`.
"""

import os
import shutil
import subprocess
import sys
import tempfile

main = sys.modules['runner.main']


def fetch(refspec: str, *, token: str = '', cwd: str | None = None) -> subprocess.CompletedProcess:
    """`git fetch origin <refspec>` in `cwd` (the process's own folder by default), never
    raising. `token` is the only credential asked when there is one, and is never in argv, the
    URL or `.git/config`; without one, git's own setup answers.

    The askpass script lives in a folder of its own: several jobs fetch into one clone at a
    time, and each deletes its script when it is done."""
    args = [*(['-C', cwd] if cwd else []), 'fetch', 'origin', refspec]
    if not token:
        return main._git(args, check=False)
    scratch = tempfile.mkdtemp(prefix='varic-askpass-')
    try:
        return subprocess.run(
            ['git', *main._delivery_mod.TOKEN_ONLY, *args],
            capture_output=True,
            text=True,
            env={
                **os.environ,
                'GIT_ASKPASS': main._write_askpass_script(scratch),
                'VARIC_GIT_TOKEN': token,
                'GIT_TERMINAL_PROMPT': '0',
            },
        )
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
