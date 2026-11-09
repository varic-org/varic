from __future__ import annotations

import json
import logging
import os
import sys
from unittest import mock

SERVICE = ['python3', 'svc.py']

SVC_PY = (
    'import os, signal, subprocess, sys, time\n'
    'signal.signal(signal.SIGTERM, signal.SIG_IGN)\n'
    "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(600)'],"
    ' start_new_session=True)\n'
    "print('PIDS', os.getpid(), child.pid, flush=True)\n"
    'time.sleep(600)\n'
)


class _Result:
    def __init__(self, text):
        self.text = text


class _Session:
    def __init__(self, shell, on_round, out):
        self.shell, self.on_round, self.out = shell, on_round, out

    def say(self, prompt, cap=None):
        text, _ = self.shell.call('run', {'argv': SERVICE, 'background': True, 'name': 'web'})
        with open(os.path.join(self.out, 'started'), 'w', encoding='utf-8') as fh:
            fh.write(text)
        self.on_round('It is running.', [])
        return _Result('It is running.')

    def interrupt(self):
        pass

    def kill(self):
        pass

    def close(self):
        pass


class _Client:
    def __init__(self, repo, out):
        self.repo, self.out, self.handed = repo, out, False

    def with_retry(self, fn, *, what=''):
        return fn()

    def observed(self, payload):
        return {'enabled': True, 'work_kinds': ['setup'], 'max_concurrent': 1, 'poll_interval_s': 1}

    def next_work(self, kinds):
        if self.handed or 'setup' not in kinds:
            return None
        self.handed = True
        return {
            'work_id': 1,
            'kind': 'setup',
            'project_id': 1,
            'repo_path': self.repo,
            'auth_mode': 'subscription',
            'approve': [' '.join(SERVICE)],
            'autonomy': 'auto',
        }

    def credential(self, work_id):
        return {
            'auth_mode': 'subscription',
            'oauth_token': 'project-token',
            'app_env': {},
            'setup_model': 'model-x',
        }

    def progress(self, work_id, **kw):
        return {'cancel': False}

    def result(self, work_id, payload):
        with open(os.path.join(self.out, 'result.json'), 'w', encoding='utf-8') as fh:
            json.dump(payload, fh)
        return {}


def main(repo: str, out: str) -> int:
    from setup_engine import conversation

    from . import config, local, setup_model
    from .main import Agent

    logging.basicConfig(level=logging.INFO, format='%(levelname)s %(message)s')
    cfg = config.Config(
        url='http://127.0.0.1:9', token='t', name='', workspace_root=os.path.join(out, 'box')
    )

    def open_session(*, shell, on_round, **_kw):
        return _Session(shell, on_round, out)

    with (
        mock.patch.object(conversation, 'open_session', side_effect=open_session),
        mock.patch.object(setup_model, '_cli', return_value='/no/cli/is/run'),
    ):
        return local.main(cfg, lambda c, local: Agent(c, client=_Client(repo, out), local=local))


if __name__ == '__main__':
    sys.exit(main(sys.argv[1], sys.argv[2]))
