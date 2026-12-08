from __future__ import annotations

import logging
import os
import shutil
import tempfile

from llm_core.runtime.scrub import AuthoredRefusal, sanitize_authored
from setup_core import transcript
from setup_core.frames import done_frame
from setup_engine import cage, container, live

from . import work as unit
from .setup_model import NotReady, conversation_kwargs

log = logging.getLogger('varic.host_agent')

_DETAIL_KEYS = ('blocked_by', 'why_partial', 'weak_check', 'where_note')

LIVE: dict = {}


def resting(work_id: int) -> bool:
    conv = LIVE.get(work_id)
    return conv is not None and conv.state in (transcript.WAITING, transcript.DONE)


class _Stop:
    def __init__(self, pipe):
        self._pipe = pipe

    def is_set(self) -> bool:
        if not self._pipe.cancel.is_set() and self._pipe.stale():
            self._pipe.post()
        return self._pipe.cancel.is_set()

    def wait(self, timeout: float) -> bool:
        return self._pipe.cancel.wait(timeout)

    def set(self) -> None:
        self._pipe.cancel.set()


def deliver(conv, items) -> None:
    for item in items:
        if item.get('kind') == 'say':
            conv.say(
                str(item.get('text') or ''),
                secrets=list(item.get('secrets') or []),
                kept=list(item.get('kept') or []),
            )
        elif item.get('kind') == 'answer':
            lift = {k: list(item.get(k) or []) for k in ('secrets', 'kept')}
            if not conv.answer(str(item.get('ask_id') or ''), item.get('value'), **lift):
                conv.say(str(item.get('text') or item.get('value') or ''))
        elif item.get('kind') == 'autonomy':
            conv.set_autonomy(str(item.get('value') or 'manual'))


def _detail(out: dict, credential: str) -> dict:
    detail = {k: str(out.get(k) or '') for k in _DETAIL_KEYS}
    detail['invented'] = list(out.get('invented') or [])
    detail['credential'] = credential
    return detail


def _ok_payload(out: dict, commit: str, machine, where: str = '') -> dict:
    detail = _detail(out, 'project')
    return {
        'ok': True,
        'runbook': out.get('runbook') or '',
        'plan': {
            'commands': [c for c in (out.get('commands') or []) if isinstance(c, dict)],
            'end_check': out.get('end_check') or [],
            'app_url': out.get('app_url') or '',
        },
        'verified': bool(out.get('verified')),
        'partial': bool(out.get('partial')),
        'commit': commit,
        'detail': detail,
        'machine': {
            **(
                {'where': where}
                if where
                else cage.summary(machine)
                if machine is not None
                else {'where': 'cage'}
            ),
            'note': detail['where_note'],
        },
        'frame': done_frame(out),
    }


def _ending(
    out: dict | None, *, stopped: bool, paused: bool, commit: str, machine, where: str = ''
) -> dict:
    out = out or {}
    if stopped:
        return {'ok': False, 'error_kind': 'stopped'}
    frame = {**done_frame(out), 'paused': True} if paused and out else None
    if paused and not out.get('verified') and not out.get('blocked_by'):
        return {'ok': False, 'error_kind': 'paused', 'frame': frame or {}}
    detail = _detail(out, 'project')
    if detail['blocked_by']:
        return {
            'ok': False,
            'error': detail['blocked_by'],
            'blocked': True,
            'detail': detail,
            'frame': frame or done_frame(out),
        }
    payload = _ok_payload(out, commit, machine, where)
    if frame:
        payload['frame'] = frame
    return payload


def run(cfg, client, work: dict, runtime, user: str, pipe, post) -> dict:
    work_id = work['work_id']
    cred = client.credential(work_id)
    workspace = container.workspace_path(
        cfg.workspace_root, project_id=work['project_id'], work_id=work_id
    )
    scratch = os.path.dirname(workspace)
    home = tempfile.mkdtemp(prefix='varic-claude-')
    built: dict = {}

    def machine(path):
        built['machine'] = cage.CageMachine(
            path,
            image=work.get('image') or cfg.image or container.DEFAULT_IMAGE,
            name=container.container_name(
                work['kind'], project_id=work['project_id'], work_id=work_id
            ),
            env=dict(cred.get('app_env') or {}),
            runtime=runtime,
            user=user,
        )
        built['machine'].start_container()
        return built['machine']

    def on_cancel():
        conv = built.get('conv')
        if conv is not None:
            conv.stop()
        if built.get('machine') is not None:
            built['machine'].interrupt()

    commit = ''

    def on_event(ev):
        pipe.event(transcript.wire(ev))
        out = ev.get('outcome')
        if ev.get('event') == 'done' and isinstance(out, dict) and out.get('verified'):
            pipe.checkpoint = _ok_payload(out, commit, built.get('machine'))
            built['handed'] = out

    try:
        try:
            spends = conversation_kwargs(cred, home, where='this worker')
        except NotReady as exc:
            raise cage.BoxFault(str(exc)) from None
        workspace, commit = unit.checkout(cfg, work=work, token=cred.get('github_token') or '')
        pipe.post(phase='thinking')
        from setup_engine import conversation

        conv = built['conv'] = conversation.Conversation(
            workspace,
            **spends,
            scratch_root=scratch,
            machine=machine,
            on_event=on_event,
            env=dict(cred.get('app_env') or {}),
            approved=list(work.get('approve') or []),
            cancel=_Stop(pipe),
            digest=str(work.get('digest') or ''),
            save_secret=pipe.secret,
            reload_env=lambda: dict(client.credential(work_id).get('app_env') or {}),
            autonomy=str(work.get('autonomy') or 'manual'),
        )
        pipe.on_cancel = on_cancel
        pipe.on_inbox = lambda items: deliver(conv, items)
        pipe.fast = lambda: resting(work_id) or bool(conv.inbox.pending())
        pipe.phase_of = lambda: conv.state if resting(work_id) else ''
        pipe.status_of = lambda: live.snapshot(conv)
        LIVE[work_id] = conv
        out = conv.run(
            str(work.get('note') or ''),
            echo=bool(work.get('echo')),
            secrets=list(work.get('secrets') or []),
            kept=list(work.get('kept') or []),
        )
        paused = conv.state == conversation.PAUSED
    except unit.CloneFailed as exc:
        log.warning('work %s could not clone: %s', work_id, exc)
        payload = {'ok': False, 'error': str(exc), 'error_kind': 'clone_failed'}
        post(payload)
        return payload
    except cage.BoxFault as exc:
        log.warning('work %s: the worker failed, not the project: %s', work_id, exc)
        payload = {
            'ok': False,
            'error': (
                f'Setup could not run on this worker: {exc}. This is a problem with the worker or '
                'varic, not with your project, and nothing in it was changed. Try again; if it '
                'happens again, run the install command from Settings › Worker on it again.'
            ),
            'error_kind': 'box_fault',
        }
        post(payload)
        return payload
    except ImportError as exc:
        log.exception('work %s: this worker is missing part of varic', work_id)
        payload = {
            'ok': False,
            'error': (
                f"This worker's copy of varic is missing a part it needs ({exc.name or exc}). "
                'Run the install command from Settings › Worker on it again, then try again.'
            ),
            'error_kind': 'box_incomplete',
        }
        post(payload)
        raise
    except AuthoredRefusal as exc:
        log.warning('work %s: the model call was refused: %s', work_id, exc)
        payload = {'ok': False, 'error': sanitize_authored(str(exc)), 'error_kind': 'model_refused'}
        post(payload)
        return payload
    except Exception:
        log.exception('work %s failed', work_id)
        payload = {
            'ok': False,
            'error': (
                'Varic was working this out and the run stopped before it finished. '
                'Nothing was saved.'
            ),
            'error_kind': 'agent_failed',
        }
        post(payload)
        raise
    finally:
        LIVE.pop(work_id, None)
        alive = built.get('machine')
        if alive is not None:
            try:
                alive.close()
            except Exception:
                log.warning('the container for work %s could not be closed', work_id)
        shutil.rmtree(workspace, ignore_errors=True)
        shutil.rmtree(home, ignore_errors=True)

    if pipe.cancel.is_set() and (out or {}).get('verified') and built.get('handed') != out:
        pipe.checkpoint = _ok_payload(out, commit, built.get('machine'))
    payload = _ending(
        out,
        stopped=pipe.cancel.is_set(),
        paused=paused,
        commit=commit,
        machine=built.get('machine'),
    )
    post(payload)
    return payload
