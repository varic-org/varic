"""The tools a repo's git hooks call that are not its own dependencies, installed once the way a
developer installs them on a laptop. Today one: the pre-commit framework, for a repo that tracks
a `.pre-commit-config.yaml` (a husky hook often runs `pre-commit` after lint-staged).

What is installed is the release's zipapp, pinned in infra/scripts/cli_versions.env (literal
copy below) and checked against its sha256 before it is kept, run by the box's python3. It
lives under REPOS_DIR beside the clones, and its bin goes on PATH for the AI's commits and the
guard's re-check alike (`worktree_home.env`). A pre-commit already on the runner's PATH is used
as it is. Fail-soft: no python3, no network or a bad download logs one line, and the hook then
reports the missing tool as it would on a laptop without it.

A sibling of main (see `main._seam_module`); main is reached as `main.<name>`.
"""

import fcntl
import hashlib
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import urllib.request

main = sys.modules['runner.main']

# Literal copies of infra/scripts/cli_versions.env (test_cli_version_lockstep checks them).
PRE_COMMIT_VERSION = '4.7.0'
PRE_COMMIT_SHA256 = '393488513aed286d7a5a978a1fe79b2f5a8802927242a2d241ff10c1a8e8c885'
URL = (
    'https://github.com/pre-commit/pre-commit/releases/download/'
    f'v{PRE_COMMIT_VERSION}/pre-commit-{PRE_COMMIT_VERSION}.pyz'
)
CONFIGS = (':(glob)**/.pre-commit-config.yaml', ':(glob)**/.pre-commit-config.yml')


def _top() -> str:
    return os.path.join(main.REPOS_DIR, '.hook-tools', f'pre-commit-{PRE_COMMIT_VERSION}')


def bin_dir() -> str:
    """The folder on PATH holding `pre-commit`, or '' while none is installed."""
    d = os.path.join(_top(), 'bin')
    return d if os.access(os.path.join(d, 'pre-commit'), os.X_OK) else ''


def needs(repo: str) -> bool:
    run = subprocess.run(['git', '-C', repo, 'ls-files', '--', *CONFIGS],
                         capture_output=True, text=True)  # fmt: skip
    return run.returncode == 0 and bool(run.stdout.strip())


def ensure(repo: str) -> str:
    """Install pre-commit when `repo` uses it and the runner's PATH has none; the bin dir."""
    try:
        return _ensure(repo)
    except OSError as e:
        print(f'[varic-runner] pre-commit install skipped: {e}', flush=True)
        return ''


def _ensure(repo: str) -> str:
    startup = main._commit_guard.STARTUP_PATH
    if not needs(repo) or bin_dir() or shutil.which('pre-commit', path=startup):
        return bin_dir()
    py = shutil.which('python3', path=startup)
    if not py:
        print("[varic-runner] pre-commit not installed: the repo's hooks run it, and this box "
              'has no python3.', flush=True)  # fmt: skip
        return ''
    top = _top()
    os.makedirs(os.path.join(top, 'bin'), exist_ok=True)
    with open(os.path.join(top, '.lock'), 'w') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if bin_dir():  # another unit installed it while this one waited
            return bin_dir()
        print(f'[varic-runner] Installing pre-commit {PRE_COMMIT_VERSION} (the repo\'s hooks '
              'run it) ...', flush=True)  # fmt: skip
        with urllib.request.urlopen(URL, timeout=120) as resp:  # noqa: S310 — fixed https URL
            body = resp.read()
        if hashlib.sha256(body).hexdigest() != PRE_COMMIT_SHA256:
            print('[varic-runner] pre-commit not installed: the download does not match its '
                  'pinned sha256.', flush=True)  # fmt: skip
            return ''
        pyz = os.path.join(top, f'pre-commit-{PRE_COMMIT_VERSION}.pyz')
        _write(pyz, body, 0o644)
        script = f'#!/bin/sh\nexec {shlex.quote(py)} {shlex.quote(pyz)} "$@"\n'
        _write(os.path.join(top, 'bin', 'pre-commit'), script.encode(), 0o755)
    return bin_dir()


def _write(path: str, data: bytes, mode: int) -> None:
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix='.tmp-')
    with os.fdopen(fd, 'wb') as fh:
        fh.write(data)
    os.chmod(tmp, mode)
    os.replace(tmp, path)
