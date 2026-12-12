from __future__ import annotations

import logging
import os
import time

from .client import Refused
from .launchers import (  # noqa: F401
    PURGE_SCRIPT,
    RUNNER_ENV,
    TEMPLATE,
    UNIT_SCRIPT,
    SubprocessLauncher,
    SystemdLauncher,
    launcher_for,
    memory_text,
    unit_name,
)

log = logging.getLogger('varic.host_agent')

PROCESS_KINDS = frozenset({'tickets', 'rulebook_scan'})

BEAT_S = 10

IDLE_EXIT_S = 60

TAIL_BYTES = 4000

# `runner/session_mode.py::TOKEN_REFUSED`: the project's runner token was rotated under it.
TOKEN_REFUSED = 3


def _one_line(value) -> str:
    return ' '.join(str(value or '').split())


def child_env(cfg, work: dict, grant: dict, repos_dir: str) -> dict:
    wid = int(work['work_id'])
    name, email = _one_line(grant.get('git_name')), _one_line(grant.get('git_email'))
    who = {
        f'GIT_{r}_{k}': v
        for r in ('AUTHOR', 'COMMITTER')
        for k, v in (('NAME', name), ('EMAIL', email))
    }
    return {
        **(who if email else {}),
        'VARIC_URL': cfg.url,
        'VARIC_RUNNER_TOKEN': grant['runner_token'],
        'VARIC_METRICS_FILE': os.path.join(
            os.path.dirname(repos_dir), 'metrics', 'ticket_costs.jsonl'
        ),
        'VARIC_RUN_DB': '0',
        'VARIC_REPOS_DIR': repos_dir,
        'VARIC_TAG': f'-w{wid}',
        'VARIC_SESSION_LANES': ','.join(work.get('lanes') or []),
        'VARIC_EXIT_WHEN_IDLE': str(IDLE_EXIT_S) if work.get('exit_when_idle') else '',
        'VARIC_MAX_CONCURRENCY': str(int(work.get('max_concurrency') or 2)),
    }


def _redact(text: str, secrets) -> str:
    for s in secrets:
        if s:
            text = text.replace(s, '[redacted]')
    return text


def _tail(path: str) -> str:
    try:
        with open(path, 'rb') as fh:
            fh.seek(0, os.SEEK_END)
            fh.seek(max(0, fh.tell() - TAIL_BYTES))
            return fh.read().decode('utf-8', 'replace')
    except OSError:
        return ''


class _Child:
    def __init__(self, work_id: int, kind: str, secrets, work: dict | None = None):
        self.work_id = work_id
        self.kind = kind
        self.work = work
        self.secrets = tuple(secrets)
        self.seq = 0
        self.last_beat = 0.0
        self.last_tail = ''
        self.cancelled = False


class Supervisor:
    def __init__(self, cfg, client, launcher):
        self.cfg = cfg
        self.client = client
        self.launcher = launcher
        self.children: dict[int, _Child] = {}

    @property
    def busy(self) -> int:
        return len(self.children)

    def spawn(self, work: dict) -> None:
        wid = int(work['work_id'])
        unit_name(wid)
        try:
            grant = self.client.runner_token(wid)
            token = grant['runner_token']
            env = child_env(self.cfg, work, grant, self.launcher.repos_dir)
            env['CLAUDE_CONFIG_DIR'] = self.launcher.claude_dir(wid)
            self.launcher.start(wid, env)
        except Refused as exc:
            log.warning('work %s was refused before its runner started: %s', wid, exc.detail)
            return
        except Exception:
            log.exception('work %s: the runner could not be started', wid)
            self.launcher.cleanup(wid)
            self._post(
                wid,
                {
                    'ok': False,
                    'error': 'The worker could not start the runner for this work.',
                    'error_kind': 'spawn_failed',
                },
            )
            return
        log.info('started %s for %s #%s', unit_name(wid), work['kind'], wid)
        self.children[wid] = _Child(wid, work['kind'], (token, self.cfg.token), work)

    def _token_rotated(self, child: _Child) -> bool:
        """The unit's runner stopped on a token that was rotated while it ran: start it again on
        the project's current token. Not when the token is unchanged -- that refusal is
        the server's answer, not a rotation -- or the unit is no longer this box's."""
        if child.work is None:
            return False
        try:
            fresh = self.client.runner_token(child.work_id)['runner_token']
        except Exception as exc:
            log.warning('work %s: no fresh runner token: %s', child.work_id, exc)
            return False
        if fresh in child.secrets:
            return False
        log.info(
            'work %s: its runner token was rotated; restarting it on the new one', child.work_id
        )
        self.launcher.cleanup(child.work_id)
        del self.children[child.work_id]
        self.spawn(child.work)
        return True

    def adopt(self) -> list:
        adopted = []
        for wid in self.launcher.running():
            try:
                token = self.client.runner_token(wid)['runner_token']
            except Refused as exc:
                log.warning('stopping %s: %s', unit_name(wid), exc.detail)
                self.launcher.stop(wid)
                self.launcher.cleanup(wid)
                continue
            self.children[wid] = _Child(wid, 'process', (token, self.cfg.token))
            adopted.append(wid)
        if adopted:
            log.info('adopted %s running runner(s): %s', len(adopted), adopted)
        dead = [wid for wid in self.launcher.leftovers() if wid not in self.children]
        if dead:
            log.info(
                'reporting %s runner(s) that ended while the agent was down: %s', len(dead), dead
            )
        for wid in dead:
            self._finish(_Child(wid, 'process', ()))
        return adopted

    def stop(self, work_id: int) -> None:
        child = self.children.get(int(work_id))
        if child is not None:
            child.cancelled = True
        self.launcher.stop(work_id)

    def stop_all(self) -> None:
        for wid in list(self.children):
            self.stop(wid)

    def poll(self) -> None:
        now = time.monotonic()
        for child in list(self.children.values()):
            if not self.launcher.active(child.work_id):
                self._finish(child)
            elif now - child.last_beat >= BEAT_S:
                self._beat(child, now)

    def _beat(self, child: _Child, now: float) -> None:
        child.last_beat = now
        child.seq = max(child.seq + 1, int(time.time()))
        tail = _redact(_tail(self.launcher.log_path(child.work_id)), child.secrets)
        frames = [{'event': 'log', 'text': tail}] if tail and tail != child.last_tail else []
        child.last_tail = tail
        try:
            answer = self.client.progress(
                child.work_id, seq=child.seq, frames=frames, phase='running', alive=True
            )
        except Refused as exc:
            if exc.status == 409:
                log.warning('%s lost its lease; stopping it', unit_name(child.work_id))
                self.launcher.stop(child.work_id)
                self.launcher.cleanup(child.work_id)
                del self.children[child.work_id]
            elif exc.status in (401, 403):
                self.stop_all()
            return
        except Exception as exc:
            log.warning('progress post failed for work %s: %s', child.work_id, exc)
            return
        if answer and answer.get('cancel') and not child.cancelled:
            log.info('varic cancelled work %s; stopping its runner', child.work_id)
            self.stop(child.work_id)

    def _finish(self, child: _Child) -> None:
        code, sig = self.launcher.exit_status(child.work_id)
        if code == TOKEN_REFUSED and not child.cancelled and self._token_rotated(child):
            return
        oom = None if child.cancelled else self.launcher.oom(child.work_id)
        if child.cancelled:
            payload = {'ok': False, 'error': 'Stopped from varic.', 'error_kind': 'cancelled'}
        elif oom is not None:
            limit = f' (limit {oom})' if oom else ''
            payload = {
                'ok': False,
                'error_kind': 'oom',
                'error': f'The worker ran out of memory{limit} and the system stopped it.',
                'detail': {'memory_limit': oom},
            }
        elif code == 0 and not sig:
            payload = {'ok': True, 'idle': True, 'exit_code': 0}
        else:
            payload = {'ok': False, 'exit_code': code, 'signal': sig, 'error_kind': 'exited'}
        payload.setdefault('exit_code', code)
        payload.setdefault('signal', sig)
        log.log(
            logging.INFO if payload['ok'] or child.cancelled else logging.WARNING,
            'work %s ended (exit %s%s%s)',
            child.work_id,
            code,
            f', {sig}' if sig else '',
            ', out of memory' if oom is not None else '',
        )
        self._post(child.work_id, payload)
        self.launcher.cleanup(child.work_id)
        self.children.pop(child.work_id, None)

    def _post(self, work_id: int, payload: dict) -> None:
        try:
            self.client.result(work_id, payload)
        except Refused as exc:
            log.warning('result for work %s was refused: %s', work_id, exc.detail)
        except Exception as exc:
            log.warning('result for work %s could not be posted: %s', work_id, exc)
