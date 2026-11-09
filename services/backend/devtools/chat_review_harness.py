"""A chat Review with the model replaced and nothing else: the fixtures every Review suite
shares. The route, the tool, the diff reader and the rows are the real ones.

`Model` is Anthropic's client, scripted a round at a time, and it remembers what it was
asked and what each tool call handed back -- which is what a Review suite asserts on.

Not a `test_*` module, so Django's discovery never collects it.
"""

import copy
import json
from types import SimpleNamespace
from unittest.mock import patch

from llm_core.prompts.chat import REVIEW_MODE_INSTRUCTIONS  # noqa: F401  (re-export)

from .factories import give_anthropic
from .subscription_harness import KEY, MODEL, frames  # noqa: F401  (re-export)
from .tests.test_chat_usage_rounds import _Round, _usage

FINDING = '## What changed\nTax went up.\n## Findings\n1. [bug] app/pricing.py: TAX is 5.\n'


def fence(findings, files) -> str:
    body = json.dumps({'findings': findings, 'files_reviewed': files})
    return f'{FINDING}## Not reviewed\nNone.\n\n```varic-review\n{body}\n```'


class Model:
    """Each step is one round: `(tool, input)` asks for a tool, a string is the answer."""

    def __init__(self, *steps):
        self.script(*steps)

    def script(self, *steps):
        """A new turn: what the model says next, with nothing asked yet. A step may be a
        callable, run when its round is asked, for something that happens mid-turn."""
        self.steps, self.asked = list(steps), []

    def stream(self, **kw):
        self.asked.append(copy.deepcopy({k: kw.get(k) for k in ('system', 'messages', 'tools')}))
        step = self.steps[len(self.asked) - 1]
        step = step() if callable(step) else step
        if isinstance(step, str):
            text = SimpleNamespace(type='text', text=step)
            return _Round([text], step, 'end_turn', _usage(430, 28, 0, 0))
        call = SimpleNamespace(
            type='tool_use', id=f't{len(self.asked)}', name=step[0], input=step[1]
        )
        return _Round([call], 'let me look', 'tool_use', _usage(400, 30, 0, 0))

    def results(self) -> list:
        """What each tool call handed back, in the order the model made them."""
        return [asked['messages'][-1]['content'][0]['content'] for asked in self.asked[1:]]

    def prompt(self, round_no=0) -> str:
        """The newest user message of a round, as text."""
        content = self.asked[round_no]['messages'][-1]['content']
        return content if isinstance(content, str) else content[-1]['text']


def on_a_key(test, project, *steps) -> Model:
    """`project` answers on its own Anthropic API key, and `steps` is what the model says."""
    type(project).objects.filter(pk=project.pk).update(model_access='api_key')
    project.model_access = 'api_key'
    give_anthropic(project, KEY, validated=True)
    model = Model(*steps)
    patcher = patch(
        'llm_core.vendor_http.anthropic_client', lambda _key: SimpleNamespace(messages=model)
    )
    patcher.start()
    test.addCleanup(patcher.stop)
    return model


def review(test, message='Review this.', mode='review', route='chat/stream', **body):
    """Send one chat message on `test.project`'s workstream with Review armed."""
    body.setdefault('stream_id', test.stream.id)
    return test.client.post(
        f'/api/devtools/{route}/?project_id={test.project.id}',
        {'message': message, 'model': MODEL, 'mode': mode, **body},
        content_type='application/json',
    )
