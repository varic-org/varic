from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import threading
import time

from setup_engine import container

from . import branch_info, executor_git
from .client import Refused

log = logging.getLogger('varic.host_agent')

BEAT_S = 5

FAST_S = 1.0

FLUSH_S = 1.0

WALL_S = 20 * 60

FRESH_S = 0.5

RESULT_TRY_S = 9 * 60
RESULT_BACKOFF_S = (2, 5, 10, 20, 30, 60)

#: `varic-setup-p1-w5` is a setup's box with Docker (`vm_run`): one a restart left running held
#: its memory, so the next setup found no room and fell back to the cage (live 2026-12-18).
BOX_CONTAINER = re.compile(
    r'^varic-(setup-\d+-\d+|setup-p[a-z0-9-]+-w\d+|agent-.+|relay(-net)?(-[0-9a-f]{10})?)$'
)


class _Pipe:
    def __init__(self, client, work_id: int):
        self.client, self.work_id = client, work_id
        self.cancel = threading.Event()
        self._pending: list = []
        self._lock = threading.Lock()
        self._posting = threading.Lock()
        self._seq = 0
        self._phase = ''
        self._last = 0.0
        self._done = threading.Event()
        self._thread = threading.Thread(target=self._pump, daemon=True, name=f'pipe-{work_id}')
        self.on_cancel = lambda: None
        self.on_inbox = None
        self.inbox_ack = self._seen = 0
        self.checkpoint: dict | None = None
        self.secrets: dict = {}
        self.fast = lambda: False
        self.phase_of = lambda: ''
        self.status_of = lambda: None

    def event(self, event: dict) -> None:
        with self._lock:
            self._pending.append(event)
            self._phase = str(event.get('event') or self._phase)

    def frame(self, frame: dict) -> None:
        """A frame that is not a step of the run: the phase stays as it was."""
        with self._lock:
            self._pending.append(frame)

    def post(self, phase: str = '') -> None:
        with self._posting:
            with self._lock:
                frames, self._pending = self._pending, []
                self._phase = phase or self._phase
                self._seq += 1
                seq, now_phase = self._seq, self.phase_of() or self._phase
                checkpoint, self.checkpoint = self.checkpoint, None
                secrets, self.secrets = self.secrets, {}
            self._last = time.monotonic()
            extra = {
                k: v
                for k, v in (
                    ('inbox_ack', self.inbox_ack),
                    ('checkpoint', checkpoint),
                    ('secrets', secrets),
                    ('status', self.status_of()),
                )
                if v
            }
            try:
                answer = self.client.progress(
                    self.work_id, seq=seq, frames=frames, phase=now_phase, **extra
                )
            except Refused as exc:
                if exc.status not in (401, 409):
                    return self._requeue(exc, frames, checkpoint, secrets)
                log.warning("work %s is no longer this box's (%s); stopping it", self.work_id, exc)
                answer = {'cancel': True}
            except Exception as exc:
                return self._requeue(exc, frames, checkpoint, secrets)
        self._heard(answer or {})
        if (answer or {}).get('cancel') and not self.cancel.is_set():
            log.info('varic stopped work %s', self.work_id)
            self.cancel.set()
            try:
                self.on_cancel()
            except Exception:
                log.warning('work %s: the command in flight could not be interrupted', self.work_id)

    def _requeue(self, exc, frames, checkpoint, secrets) -> None:
        log.warning('progress post failed for work %s: %s', self.work_id, exc)
        with self._lock:
            self._pending[:0] = frames
            self.checkpoint = self.checkpoint or checkpoint
            self.secrets = {**secrets, **self.secrets}

    def _heard(self, answer: dict) -> None:
        receiver = self.on_inbox
        with self._lock:
            items = (answer.get('inbox') or []) if receiver is not None else []
            fresh = sorted(
                (i for i in items if int(i.get('id') or 0) > self._seen),
                key=lambda i: int(i['id']),
            )
        for item in fresh:
            try:
                receiver([item])
            except Exception:
                log.warning('work %s: message %s not handed over yet', self.work_id, item['id'])
                break
            with self._lock:
                self._seen = int(item['id'])
                self.inbox_ack = max(self.inbox_ack, self._seen)
        if answer.get('recorded'):
            self.event({'event': 'recorded', **answer['recorded']})

    def secret(self, name: str, value: str) -> None:
        with self._lock:
            self.secrets[name] = value

    def stale(self) -> bool:
        return time.monotonic() - self._last >= FRESH_S

    def _pump(self) -> None:
        while not self._done.wait(FLUSH_S):
            with self._lock:
                pending = bool(self._pending)
            try:
                beat = FAST_S if self.fast() else BEAT_S
                if pending or time.monotonic() - self._last >= beat:
                    self.post()
            except Exception:
                log.exception('work %s: a beat failed', self.work_id)

    def start(self) -> None:
        self._thread.start()

    def close(self) -> None:
        self._done.set()
        if self._thread.is_alive():
            self._thread.join()
        with self._lock:
            pending = bool(self._pending or self.checkpoint or self.secrets)
        if pending:
            self.post()


class CloneFailed(RuntimeError):
    pass


def _git(args, cwd=None, timeout=900, auth=None, protocols=None):
    try:
        executor_git._git(cwd, args, timeout, protocols=protocols or executor_git.SYNC_PROTOCOLS,
                          auth=auth)  # fmt: skip
    except executor_git.GitError as exc:
        raise CloneFailed(exc.msg[:300]) from None


_MIRRORS: dict = {}


def _remote(repo: str) -> str:
    return f'https://github.com/{repo}.git'


def checkout(
    cfg,
    *,
    work,
    token: str,
    workspace: str = '',
    clone=False,
    facts: dict | None = None,
    mirror_scope: str = '',
) -> tuple[str, str]:
    """`ref`, else the project's default branch, else the mirror's HEAD -- GitHub's default
    branch, never a guessed name. `facts`, when given, is filled with `branch_info.remote`."""
    mirror = container.mirror_path(cfg.workspace_root, project_id=work['project_id'])
    if mirror_scope:
        mirror = f'{mirror}-{mirror_scope}'
    workspace = workspace or container.workspace_path(
        cfg.workspace_root, project_id=work['project_id'], work_id=work['work_id']
    )
    remote = _remote(work['github_repo'])
    os.makedirs(os.path.dirname(mirror), exist_ok=True)
    with _MIRRORS.setdefault(mirror, threading.Lock()):
        with executor_git.credential(token) as auth:
            if os.path.isdir(mirror):
                _git(['remote', 'set-url', 'origin', remote], cwd=mirror)
                _git(['fetch', '--prune', 'origin', '+refs/heads/*:refs/heads/*'], cwd=mirror,
                     auth=auth)  # fmt: skip
            else:
                _git(['clone', '--mirror', remote, mirror], auth=auth)

        shutil.rmtree(workspace, ignore_errors=True)
        os.makedirs(os.path.dirname(workspace), exist_ok=True)
        ref = work.get('ref') or work.get('default_branch') or 'HEAD'
        if clone:
            try:
                _git(['clone', '--quiet', '--no-checkout', mirror, workspace], protocols=('file',))
                _git(['remote', 'set-url', 'origin', remote], cwd=workspace)
                _git(['checkout', '--quiet', '--detach', ref], cwd=workspace)
            except CloneFailed:
                shutil.rmtree(workspace, onerror=lambda f, p, _: (os.chmod(p, 0o700), f(p)))
                raise
        else:
            _git(['worktree', 'add', '--detach', workspace, ref], cwd=mirror)
        if facts is not None:
            with executor_git.credential(token) as auth:
                facts.update(branch_info.remote(mirror, workspace, ref, auth))
    head = executor_git._git(workspace, ['rev-parse', 'HEAD'], 30)
    return workspace, head.decode('ascii', 'replace').strip()


def run_unit(
    cfg, client, work: dict, *, runtime: container.Runtime, user: str = '', local: bool = False
) -> dict:
    work_id = work['work_id']
    pipe = _Pipe(client, work_id)
    pipe.post(phase='thinking' if local else 'cloning')
    pipe.start()

    def post(payload):
        pipe.close()
        _post(client, work_id, payload)

    try:
        if local:
            from . import setup_unit_local

            return setup_unit_local.run(cfg, client, work, pipe, post)
        from . import setup_unit

        return setup_unit.run(cfg, client, work, runtime, user, pipe, post)
    finally:
        pipe.close()


def _post(client, work_id: int, payload: dict) -> None:
    deadline = time.monotonic() + RESULT_TRY_S
    waits = iter(RESULT_BACKOFF_S)
    while True:
        try:
            client.result(work_id, payload)
            return
        except Refused as exc:
            if exc.status < 500:
                log.warning('result for work %s was refused: %s', work_id, exc.detail)
                return
            why = str(exc)
        except Exception as exc:
            why = str(exc)
        wait = next(waits, RESULT_BACKOFF_S[-1])
        if time.monotonic() + wait > deadline:
            log.error('result for work %s never landed (%s); giving up', work_id, why)
            return
        log.warning('result for work %s did not land (%s); retrying in %ss', work_id, why, wait)
        time.sleep(wait)


def sweep(cfg, runtime: container.Runtime) -> int:
    removed = 0
    listed = subprocess.run(
        [runtime.bin, 'ps', '-a', '--format', '{{.ID}} {{.Names}}'],
        capture_output=True,
        text=True,
        timeout=120,
    )
    ours = [
        line.split()[0]
        for line in (listed.stdout or '').splitlines()
        if len(line.split()) == 2 and BOX_CONTAINER.match(line.split()[1])
    ]
    for cid in ours:
        subprocess.run([runtime.bin, 'rm', '--force', '--volumes', cid], capture_output=True,
                       timeout=120)  # fmt: skip
        removed += 1
    root = cfg.workspace_root
    if not os.path.isdir(root):
        return removed
    cutoff = time.time() - 3600
    for project in os.listdir(root):
        wt = os.path.join(root, project, 'wt')
        if not os.path.isdir(wt):
            continue
        for unit in os.listdir(wt):
            path = os.path.join(wt, unit)
            try:
                if os.path.getmtime(path) < cutoff:
                    shutil.rmtree(path, ignore_errors=True)
                    removed += 1
            except OSError:
                continue
    return removed
