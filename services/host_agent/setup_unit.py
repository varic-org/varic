from __future__ import annotations

import logging
import os
import shutil
import tempfile

from llm_core.runtime.scrub import AuthoredRefusal, sanitize_authored
from setup_core import naming_rules, transcript
from setup_core.frames import done_frame
from setup_engine import cage, container, live, runtime_fill
from setup_engine.runtime_install import StoreConfig
from setup_engine.runtime_store import NATIVE, Store, slug

from . import work as unit
from .setup_model import NotReady, conversation_kwargs

log = logging.getLogger('varic.host_agent')

_DETAIL_KEYS = ('blocked_by', 'why_partial', 'weak_check', 'where_note')

LIVE: dict = {}


def naming_said(post, root: str, pipe=None):
    """`post`, telling Varic the issue-key rule the repository's own files ask for, if any
    (`naming_rules`): a suggestion for Workspace settings › Naming, never applied here. Said
    at once on `pipe` too: a setup session stays open after its work, and the result only
    comes when it ends (seen live 2026-12-15)."""
    found = naming_rules.detect(root)
    if found and pipe is not None:
        pipe.frame({'event': 'naming_rule', 'found': found})
    return (lambda payload: post({**payload, 'naming_rule': found})) if found else post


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


def store_config(cfg, plane: str, *, image: str = '', runtime=None, user: str = ''):
    """The plane's runtime store. With no store or no mise configured the pre-step still
    detects, and tells the agent this machine cannot install a runtime (`runtime_prep`)."""
    cage_ = plane == 'cage'
    root = cfg.runtime_store
    return StoreConfig(
        root=root,
        inner=runtime_fill.STORE if cage_ else os.path.join(root, NATIVE) if root else '',
        mise_bin=cfg.mise_bin,
        plane=plane,
        image=image if cage_ else '',
        runtime_bin=runtime.bin if cage_ and runtime is not None else '',
        user=user if cage_ else '',
        max_gb=cfg.runtime_store_max_gb,
    )


def gc_store(cfg, plane: str) -> None:
    """At start: a dead fill's leftovers go, and the store is brought under its cap."""
    if not cfg.runtime_store:
        return
    try:
        Store(cfg.runtime_store, NATIVE if plane == 'native' else slug(cfg.image or container.DEFAULT_IMAGE),
              cfg.runtime_store_max_gb).gc()  # fmt: skip
    except Exception as exc:  # noqa: BLE001 -- a full store is said at the next fill, by name
        log.warning('runtime store %s: %s', cfg.runtime_store, exc)


def _ok_payload(out: dict, commit: str, machine, where: str = '') -> dict:
    detail = _detail(out, 'project')
    rts = dict(out.get('runtimes') or {})
    return {
        'ok': True,
        'runbook': out.get('runbook') or '',
        'plan': {
            # What ran: a refused command, or one still waiting on a yes, is not a step.
            'commands': [
                c
                for c in (out.get('commands') or [])
                if isinstance(c, dict) and not c.get('refused') and not c.get('waiting')
            ],
            'end_check': out.get('end_check') or [],
            'app_url': out.get('app_url') or '',
            **({'runtimes': rts} if rts else {}),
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
    # End session on a run that had already stopped on a wall keeps the wall (F9): the person
    # ended a blocked conversation, not a run in flight, and the reason is still the reason.
    if stopped and (out.get('verified') or out.get('partial')):
        # It worked, then they ended the session: recorded as what it proved, and ended.
        payload = _ok_payload(out, commit, machine, where)
        payload['detail']['ended'] = True
        return payload
    if stopped and not out.get('blocked_by'):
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
    image = work.get('image') or cfg.image or container.DEFAULT_IMAGE

    from setup_engine import vm_run

    # A fresh box with Docker when the machine can run one (VM, else Sysbox); saved as the
    # project's template when verified (R855). None: the cage.
    setup_vm = (
        vm_run.from_env(project_id=work['project_id'], work_id=work_id) if cfg.setup_boxes else None
    )
    in_vm = setup_vm is not None

    def machine(path, runtimes=None, chosen=None):
        if in_vm:
            built['machine'] = setup_vm.machine(path, env=dict(cred.get('app_env') or {}))
            built['machine'].start_container()
            return built['machine']
        # `chosen`: the repository's own image (`image_turn`), at its own root, as Varic's user.
        built['machine'] = cage.CageMachine(
            path,
            image=chosen.image if chosen else image,
            name=container.container_name(
                work['kind'], project_id=work['project_id'], work_id=work_id
            ),
            env=dict(cred.get('app_env') or {}),
            runtime=runtime,
            user=chosen.user if chosen else user,
            runtimes=runtimes,
            **(chosen.cage() if chosen else {}),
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
    out = None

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
        branch: dict = {}
        workspace, commit = unit.checkout(
            cfg, work=work, token=cred.get('github_token') or '', facts=branch
        )
        post = naming_said(post, workspace, pipe)
        pipe.post(phase='thinking')
        from setup_engine import conversation, image_turn

        allowed = str(work.get('repo_image') or '')
        ctx = image_turn.ImageCtx(work['project_id'], runtime, allowed, user) if runtime else None
        machine.plane = 'vm' if in_vm else 'cage'
        machine.memory = setup_vm.memory if in_vm else ()
        if in_vm:  # the repository's own compose builds its images inside the VM
            ctx = None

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
            runtimes=None
            if in_vm
            else store_config(cfg, 'cage', image=image, runtime=runtime, user=user),
            prior_runtimes=dict(work.get('prior_runtimes') or {}),
            branch=branch,
            image=ctx,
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
        if setup_vm is not None:
            saved = setup_vm.finish(verified=bool((out or {}).get('verified')))
            if saved and alive is not None:
                alive.template = saved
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
