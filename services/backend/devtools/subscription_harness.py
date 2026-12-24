"""A project on this computer that spends its Claude subscription, with the model's CLI
replaced at the one seam (`ClaudeSession`): the fixtures every suite that drives a
subscription turn shares.

Not a `test_*` module, so Django's discovery never collects it, and `_OnTheSubscription`
carries no test of its own, so binding it in a suite adds nothing to the census.
"""

import json
import os
import threading
from unittest.mock import patch

from django.test import TransactionTestCase, override_settings, tag

from credentials_core import ANTHROPIC, ANTHROPIC_SUBSCRIPTION

from . import subscription_llm
from .credresolve import write_secret
from .factories import vendor_model
from .models import Project
from .tests.test_local_box import _Create

OAUTH = 'sk-ant-oat01-FAKE-subscription-llm-token'
KEY = 'sk-ant-api03-FAKE-subscription-llm-key'
MODEL = 'claude-sonnet-5-5'
CLI = '/opt/varic/bin/claude'


class _Result:
    def __init__(self, text):
        self.text, self.tokens_input, self.tokens_output = text, 120, 30


class FakeSession:
    """`ClaudeSession`, scripted. `script(session)` plays the model: it may call the tools
    it was given (`session.sources.call`) and returns the answer, or raises."""

    made: list = []
    script = staticmethod(lambda s: 'the answer')

    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.sources = kwargs['sources']
        self.cwd_entries = sorted(os.listdir(kwargs['project_root']))
        self.ended = self.closed = False
        self.release = threading.Event()
        FakeSession.made.append(self)

    def connect(self):
        pass

    def say(self, prompt):
        self.prompt = prompt
        text = type(self).script(self)
        # The harness says each round as the CLI hands it over; the answer is their join.
        for piece in text.split('\n\n') if text else []:
            (self.kwargs.get('on_delta') or (lambda _t: None))(piece)
        return _Result(text)

    def end_cli(self):
        self.ended = True
        self.release.set()

    def close(self):
        self.closed = True


def frames(response) -> list:
    body = b''.join(response.streaming_content).decode()
    return [json.loads(line[6:]) for line in body.split('\n\n') if line.startswith('data: ')]


@tag('desktop')
@override_settings(BOX_RPC_TRANSPORT='inproc', MODEL_ACCESS_SUBSCRIPTION_STORE=True)
class _OnTheSubscription(TransactionTestCase):
    """Committed rows, not a test transaction: the CLI's tools and the credential stamp run
    on the turn's own threads, each with its own database connection."""

    create = _Create.create

    def setUp(self):
        _Create.setUp(self)
        res = self.create(repo_path=str(self.repo), model=vendor_model('anthropic'))
        self.project = Project.objects.get(pk=res.json()['id'])
        write_secret(self.project, ANTHROPIC, OAUTH, kind=ANTHROPIC_SUBSCRIPTION)
        FakeSession.made = []
        FakeSession.script = staticmethod(lambda s: 'the answer')
        for target, value in (
            ('llm_core.harnesses.claude.session.ClaudeSession', FakeSession),
            ('devtools.subscription_llm.shutil.which', lambda _name: CLI),
        ):
            patcher = patch(target, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def send(self, message='What is in notes.txt?', route='chat/stream', project=None, **body):
        return self.client.post(
            f'/api/devtools/{route}/?project_id={(project or self.project).id}',
            {'message': message, 'model': MODEL, **body},
            content_type='application/json',
        )

    def free_slots(self) -> int:
        return subscription_llm._slots._value
