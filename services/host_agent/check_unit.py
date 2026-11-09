from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

from agents_core import secret_shapes

from . import executor
from .work import _post

KINDS = ('check',)
TIMEOUT_S = 120
MAX_OUT = 256 * 1024
SECRET_NAME = re.compile(secret_shapes.NAME, re.I)
MIN_SECRET_LEN = 12
SECRET = secret_shapes.SHAPE


def run(cfg, client, work: dict) -> dict:
    gh = client.credential(work['work_id'])
    env = {k: v for k, v in os.environ.items() if not k.startswith('VARIC_')}
    if gh.get('github_token'):
        env['GH_TOKEN'] = gh['github_token']
    if gh.get('github_repo'):
        env['GH_REPO'] = gh['github_repo']
    code = work.get('repo_path') or _code(cfg, work)
    try:
        # stdin: not the tether's pipe, which a thread blocks reading; Git's bash hangs at start on it
        done = subprocess.run([_bash(), '-c', work['script']], capture_output=True, text=True,
                              errors='replace', env=env, timeout=TIMEOUT_S, stdin=subprocess.DEVNULL,
                              cwd=code if Path(code).is_dir() else cfg.workspace_root)  # fmt: skip
        payload = (
            {'ok': True, 'detail': {'output': _redact(done.stdout[:MAX_OUT], env)}}
            if done.returncode == 0
            else {
                'ok': False,
                'error': f'exit {done.returncode}: {_redact(done.stderr.strip(), env)[-300:]}',
            }
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        payload = {'ok': False, 'error': str(exc)[:300]}
    _post(client, work['work_id'], payload)
    return payload


def _code(cfg, work: dict) -> str:
    """The project's ref clone; a job of an agent with no project runs in the workspace root."""
    if work.get('project_id') is None:
        return cfg.workspace_root
    return str(executor.ref_root(cfg.workspace_root)(work['project_id']))


def _redact(text: str, env: dict) -> str:
    # The box's own settings too: the script never gets them, but it can read its parent's.
    for name, value in {**os.environ, **env}.items():
        if SECRET_NAME.search(name) and len(value) >= MIN_SECRET_LEN:
            text = text.replace(value, '[secret]')
    return SECRET.sub('[secret]', text)


def _bash() -> str:
    """bash; on Windows Git's, not WSL's (which sees neither this machine's gh nor its folders)."""
    git = shutil.which('git')
    found = git and Path(git).resolve().parents[1] / 'bin' / 'bash.exe'
    if os.name == 'nt' and found and found.exists():
        return str(found)
    return shutil.which('bash') or 'sh'
