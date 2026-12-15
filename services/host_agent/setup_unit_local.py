from __future__ import annotations

import logging
import os
import tempfile
import threading

from llm_core.runtime.scrub import AuthoredRefusal, sanitize_authored
from setup_core import transcript
from setup_engine import live

from . import branch_info, executor_git, local
from .setup_model import NotReady, conversation_kwargs
from .setup_unit import (
    LIVE,
    _ending,
    _ok_payload,
    _Stop,
    deliver,
    naming_said,
    resting,
    store_config,
)

log = logging.getLogger('varic.host_agent')

WHERE = 'this machine'

OPEN: dict = {}
CLOSING: dict = {}


def _head(repo: str) -> str:
    try:
        return executor_git._git(repo, ['rev-parse', 'HEAD'], 30).decode('ascii', 'replace').strip()
    except executor_git.GitError:
        return ''


def _closed(cfg, work_id: int, conv, home: str) -> None:
    """Behind the run: once the conversation is torn down its CLI has gone, and only then
    does its home stay removed (a CLI still leaving writes its transcript back into one
    removed under it)."""
    conv.torn.wait()
    OPEN.pop(work_id, None)
    local.drop_home(home)
    local.forget(cfg, work_id)
    CLOSING.pop(work_id, None)


def run(cfg, client, work: dict, pipe, post) -> dict:
    work_id = work['work_id']
    home = tempfile.mkdtemp(prefix=local.CLI_HOME_PREFIX)
    built: dict = {}
    commit = ''

    def on_cancel():
        if built.get('conv') is not None:
            built['conv'].stop()

    def on_event(ev):
        pipe.event(transcript.wire(ev))
        out = ev.get('outcome')
        if ev.get('event') == 'done' and isinstance(out, dict) and out.get('verified'):
            pipe.checkpoint = _ok_payload(out, commit, None, WHERE)
            built['handed'] = out

    def failed(sentence: str, kind: str) -> dict:
        payload = {'ok': False, 'error': sentence, 'error_kind': kind}
        post(payload)
        return payload

    try:
        cred = client.credential(work_id)
        repo = str(work.get('repo_path') or cred.get('repo_path') or '')
        if not repo or not os.path.isdir(repo):
            raise NotReady(
                f"The project's folder {repo or '(none)'} is not on this computer any more. "
                'Put it back, or point the project at where it is now.'
            )
        spends = conversation_kwargs(cred, home)
        post = naming_said(post, repo, pipe)
        commit = _head(repo)
        from setup_engine import conversation

        local.note(cfg, work_id, repo, home)
        conv = built['conv'] = conversation.Conversation(
            repo,
            **spends,
            on_event=on_event,
            env=dict(cred.get('app_env') or {}),
            approved=list(work.get('approve') or []),
            cancel=_Stop(pipe),
            digest=str(work.get('digest') or ''),
            save_secret=pipe.secret,
            reload_env=lambda: dict(client.credential(work_id).get('app_env') or {}),
            autonomy=str(work.get('autonomy') or 'manual'),
            runtimes=store_config(cfg, 'native'),
            prior_runtimes=dict(work.get('prior_runtimes') or {}),
            branch=branch_info.local(repo),
        )
        pipe.on_cancel = on_cancel
        pipe.on_inbox = lambda items: deliver(conv, items)
        pipe.fast = lambda: resting(work_id) or bool(conv.inbox.pending())
        pipe.phase_of = lambda: conv.state if resting(work_id) else ''
        pipe.status_of = lambda: live.snapshot(conv)
        LIVE[work_id] = OPEN[work_id] = conv
        closer = CLOSING[work_id] = threading.Thread(
            target=_closed,
            args=(cfg, work_id, conv, home),
            daemon=True,
            name=f'setup-closed-{work_id}',
        )
        closer.start()
        built['closing'] = True
        out = conv.run(
            str(work.get('note') or ''),
            echo=bool(work.get('echo')),
            secrets=list(work.get('secrets') or []),
            kept=list(work.get('kept') or []),
        )
        paused = conv.state == conversation.PAUSED
    except NotReady as exc:
        log.warning('work %s cannot start: %s', work_id, exc)
        return failed(str(exc), 'not_ready')
    except AuthoredRefusal as exc:
        log.warning('work %s: the model call was refused: %s', work_id, exc)
        return failed(sanitize_authored(str(exc)), 'model_refused')
    except Exception:
        log.exception('work %s failed', work_id)
        failed(
            'Varic was working this out and the run stopped before it finished. '
            'Nothing was saved, and nothing in your folder was changed.',
            'agent_failed',
        )
        raise
    finally:
        LIVE.pop(work_id, None)
        if not built.get('closing'):
            local.drop_home(home)

    if pipe.cancel.is_set() and (out or {}).get('verified') and built.get('handed') != out:
        pipe.checkpoint = _ok_payload(out, commit, None, WHERE)
    payload = _ending(
        out, stopped=pipe.cancel.is_set(), paused=paused, commit=commit, machine=None, where=WHERE
    )
    post(payload)
    return payload
