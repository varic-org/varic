from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

from django.conf import settings

from agents_core import harnesses
from agents_core.sandbox import detect, has_image, image

SIZE = {'download_mb': 550, 'disk_mb': 2100}
BUILD = {'running': False, 'error': '', 'phase': ''}
START_S = 180
_CACHE = {'at': 0.0, 'value': None}


def _flags_path() -> Path:
    return Path(os.environ.get('VARIC_DATA_DIR') or settings.BASE_DIR, 'agents_sandbox.json')


def _flags() -> dict:
    try:
        return json.loads(_flags_path().read_text())
    except (OSError, ValueError):
        return {}


def decline() -> dict:
    """ "Not now": agents run on this computer until the sandbox is set up."""
    _flags_path().write_text(json.dumps({**_flags(), 'declined': True}))
    _CACHE['at'] = 0
    return status()


def ensure_general(user) -> None:
    """One ready-to-chat agent on the first project on this computer, once per install: deleting
    it is respected."""
    if _flags().get('general_seeded'):
        return
    from . import agents, local_box
    from .models import Agent, Project

    project = next((p for p in Project.objects.filter(Project.access_q(user)).order_by('id')
                    if local_box.runs_here(p)), None)  # fmt: skip
    if project is None:
        return
    try:
        agents.create(user, project.workspace, project=project, template=Agent.GENERAL, data={'name': 'General', 'instructions':
                      'You are a helpful assistant for this project. Answer questions, and read its files when that helps.'})  # fmt: skip
    except ValueError:
        pass
    _flags_path().write_text(json.dumps({**_flags(), 'general_seeded': True}))


def health() -> dict:
    found = harnesses.health()
    missing = [h['message'] for h in found.values() if not h['installed']]
    return {'installed': any(h['installed'] for h in found.values()), 'version': None, 'bin': None,
            'message': ' '.join(missing), 'harnesses': found, 'sandbox': status()}  # fmt: skip


def status() -> dict:
    if _CACHE['value'] and time.monotonic() - _CACHE['at'] < 15:
        return _CACHE['value']
    rt, up = detect()
    if not rt:
        note = 'Install Docker Desktop or Podman to sandbox agents.'
    else:
        note = '' if up else f'{rt.name.capitalize()} is installed but not running.'
    if BUILD['running']:
        note = BUILD['phase']
    value = {'runtime': rt.name if rt else None, 'ready': up, 'message': note,
             'image': bool(up and has_image(rt)), 'building': BUILD['running'],
             'error': BUILD['error'], 'declined': bool(_flags().get('declined')), **SIZE}  # fmt: skip
    _CACHE.update(at=time.monotonic(), value=value)
    return value


def _start_desktop(rt) -> bool:
    """Open Docker Desktop (macOS, Windows). Podman and Linux docker run as a service: not ours."""
    if rt.name != 'docker':
        return False
    if sys.platform == 'darwin':
        subprocess.Popen(['open', '-a', 'Docker'])
        return True
    if os.name == 'nt':
        app = os.path.join(os.environ.get('ProgramFiles', r'C:\Program Files'), 'Docker', 'Docker',
                           'Docker Desktop.exe')  # fmt: skip
        if os.path.exists(app) or shutil.which('Docker Desktop.exe'):
            subprocess.Popen([app], creationflags=getattr(subprocess, 'DETACHED_PROCESS', 0))
            return True
    return False


def _progress(line: str) -> None:
    step = line.split('] ', 1)[-1].split(': ', 1)[-1]
    BUILD['phase'] = f'Building the sandbox: {step.removeprefix("RUN ")[:90]}'
    _CACHE['at'] = 0


def setup() -> dict:
    """Start Docker Desktop if it is installed but not running, then build the image, in the
    background, once the person has agreed to the download."""
    rt, up = detect()
    if not rt:
        raise ValueError('Install Docker Desktop or Podman first.')
    if BUILD['running'] or (up and has_image(rt)):
        return status()
    if not up and not _start_desktop(rt):
        raise ValueError(f'Start {rt.name.capitalize()} first.')

    def work():
        try:
            if not up:
                deadline = time.monotonic() + START_S
                while not detect()[1]:
                    if time.monotonic() > deadline:
                        raise RuntimeError('Docker Desktop did not start within 3 minutes.')
                    time.sleep(3)
            BUILD['phase'] = 'Downloading and building the sandbox — a few minutes.'
            _CACHE['at'] = 0
            image(rt, _progress)
            BUILD['error'] = ''
        except Exception as exc:
            BUILD['error'] = str(exc)
        finally:
            BUILD['running'] = False
            _CACHE['at'] = 0

    BUILD.update(running=True, error='', phase='' if up else 'Starting Docker Desktop…')
    _CACHE['at'] = 0
    threading.Thread(target=work, daemon=True).start()
    return status()


def sweep(project, agent_id: int, sandbox: bool) -> list[dict]:
    """A deleted agent's worktrees in the project's folder: the empty ones go; -> [{path, branch}]
    of those left with work in them (`path` None for a branch whose folder is gone)."""
    from agents_core import worktrees

    from . import local_box

    repo = local_box.repo_path(project) if project is not None else ''
    if not repo:  # no project: its scratch folder holds no worktrees
        return []
    rt, up = detect()
    try:
        kept = worktrees.sweep(repo, agent_id, boxed=sandbox, required=bool(up and has_image(rt)))
    except Exception:
        logging.getLogger('varic.devtools').exception('agent %s: worktrees not swept', agent_id)
        return []
    trees = [Path(repo, worktrees.DIR, k) for k in kept]
    return [{'path': str(t) if t.is_dir() else None, 'branch': f'varic/{t.name}'} for t in trees]
