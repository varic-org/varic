from __future__ import annotations

import contextlib
import logging
import shutil
from pathlib import Path

from setup_engine import container

from . import executor, executor_git
from .work import _post, _remote

log = logging.getLogger('varic.host_agent')

KINDS = ('clone', 'purge')

CLONE_TIMEOUT_S = 8 * 60


def clone(root: Path, url: str, ref: str, *, token: str = '') -> str:
    fresh = not (root / '.git').is_dir()
    try:
        if fresh:
            shutil.rmtree(root, ignore_errors=True)
            root.mkdir(parents=True)
            executor_git._git(root, ['init', '-q'], 30)
            executor_git._git(root, ['remote', 'add', 'origin', url], 30)
        executor_git._git(root, ['remote', 'set-url', 'origin', url], 30)
        with executor_git.credential(token) as auth:
            ref = ref or _remote_default(root, auth)
            return executor_git.sync(root, ref, CLONE_TIMEOUT_S, auth=auth)['sha']
    except BaseException:
        if fresh:
            shutil.rmtree(root, ignore_errors=True)
            with contextlib.suppress(OSError):
                root.parent.rmdir()
        raise


def _remote_default(root: Path, auth) -> str:
    """The branch origin's HEAD names -- GitHub's default branch, never a guessed name."""
    out = executor_git._git(root, ['ls-remote', '--symref', 'origin', 'HEAD'], 60,
                            protocols=executor_git.SYNC_PROTOCOLS, auth=auth)  # fmt: skip
    for line in out.decode('utf-8', 'replace').splitlines():
        if line.startswith('ref: refs/heads/') and line.endswith('\tHEAD'):
            return line.split()[1].removeprefix('refs/heads/')
    raise executor_git.GitError('notfound', 'The repository names no default branch.')


def repo_slug(github_repo: str) -> str:
    s = github_repo.strip().removesuffix('.git')
    if 'github.com' in s:
        s = s.split('github.com', 1)[1].lstrip('/:')
    return s.strip('/').replace('/', '-') or 'project'


def _serves_repo_elsewhere(ws: Path, project_id: int, github_repo: str) -> bool:
    want = _remote(github_repo)
    for ref in (ws / 'projects').glob('*/ref'):
        if ref.parent.name == str(project_id):
            continue
        try:
            got = executor_git._git(ref, ['config', '--get', 'remote.origin.url'], 30)
        except executor_git.GitError:
            continue
        if got.decode('utf-8', 'replace').strip() == want:
            return True
    return False


def purge(cfg, launcher, work: dict) -> list:
    pid = int(work['project_id'])
    ws = Path(cfg.workspace_root)
    mirror = Path(container.mirror_path(str(ws), project_id=pid))
    mine = [ws / 'projects' / str(pid), mirror.parent]
    for path in mine:
        shutil.rmtree(path, ignore_errors=True)
    left = [str(p) for p in mine if p.exists()]
    repo = work.get('github_repo') or ''
    if repo and not _serves_repo_elsewhere(ws, pid, repo):
        left += launcher.purge_repo(repo_slug(repo))
    return left


def run(cfg, client, work: dict, launcher) -> dict:
    work_id = work['work_id']
    root = executor.ref_root(cfg.workspace_root)(work['project_id'])
    if work['kind'] == 'purge':
        left = purge(cfg, launcher, work)
        payload = {'ok': not left}
        if left:
            payload['error'] = f'This worker could not remove {", ".join(left)}.'
        _post(client, work_id, payload)
        return payload

    client.progress(work_id, seq=1, frames=[], phase='cloning')
    token = client.credential(work_id).get('github_token') or ''
    ref = work.get('ref') or work.get('default_branch') or ''
    try:
        head = clone(root, _remote(work['github_repo']), ref, token=token)
        payload = {'ok': True, 'detail': {'head': head}}
    except executor_git.GitError as exc:
        log.warning('clone for work %s failed: %s', work_id, exc.msg)
        payload = {
            'ok': False,
            'error': exc.msg,
            'error_kind': 'clone_failed',
        }
    _post(client, work_id, payload)
    return payload
