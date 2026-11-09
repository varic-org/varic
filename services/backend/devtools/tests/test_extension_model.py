"""The cloud plane's model transport, and the one promise it makes to `resolver_core`.

`seams.ModelRunner`'s contract is explicit: "Raises on transport failure; retries belong
inside the implementation." A resolver spends dozens of API calls per build and a 429 or a
502 on any one of them is ordinary, so an implementation with no retry policy at all hands
every transient blip straight to the arc.

WHAT THIS PINS is that the policy is DECLARED here rather than inherited by accident. The
`anthropic` client retries on its own — connection errors, 408, 409, 429 and 5xx, with
exponential backoff and jitter, honouring `retry-after` — and that is the right policy;
what it was not, until this test existed, was a decision anybody had made. Relying on a
library default is how a spend cap gets changed by a `pip install`.

NOT DB-GATED: no models, no database.

Run:
    cd services/backend && DJANGO_SETTINGS_MODULE=config.settings \\
        python -m unittest devtools.tests.test_extension_model -v
"""

import os
import sys
import types
from unittest import TestCase, mock

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from devtools.extension import model as extension_model


class Reply:
    content = ()


class FakeMessages:
    def __init__(self, calls):
        self.calls = calls

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return Reply()


class FakeClient:
    def __init__(self, **kwargs):
        FakeClient.built.append(kwargs)
        self.messages = FakeMessages(FakeClient.sent)


def fake_anthropic():
    FakeClient.built = []
    FakeClient.sent = []
    module = types.ModuleType('anthropic')
    module.Anthropic = FakeClient
    return module


class RetryPolicyTests(TestCase):
    def _run_turn(self):
        module = fake_anthropic()
        with mock.patch.dict(sys.modules, {'anthropic': module}):
            extension_model.AnthropicModelRunner('sk-test').run_turn(
                system='s', transcript=[], tools=[]
            )
        return FakeClient.built[0]

    def test_the_retry_budget_is_declared_not_inherited(self):
        """A transport with no stated retry budget is a spend cap set by whatever version
        of the SDK happens to be installed."""
        self.assertEqual(self._run_turn().get('max_retries'), extension_model.MAX_RETRIES)

    def test_the_budget_is_small_because_retries_multiply_model_spend(self):
        """Every retry is another paid call. The seam wants the transient blip absorbed,
        not a build that quietly costs four times what it looks like."""
        self.assertGreaterEqual(extension_model.MAX_RETRIES, 1)
        self.assertLessEqual(extension_model.MAX_RETRIES, 3)


class _Tool:
    def __init__(self, name):
        self.name = name
        self.description = f'{name}.'
        self.schema = {'path': 'str'}


class PromptCacheTests(TestCase):
    """A build spends dozens of turns over the SAME system prompt and tool list with a
    growing transcript: the static prefix carries explicit breakpoints and the transcript
    tail the automatic one, so every turn after the first reads what the last one wrote."""

    def _sent(self, tools):
        module = fake_anthropic()
        with mock.patch.dict(sys.modules, {'anthropic': module}):
            extension_model.AnthropicModelRunner('sk-test').run_turn(
                system='s', transcript=[], tools=tools
            )
        return FakeClient.sent[0]

    def test_the_static_prefix_and_the_tail_carry_the_breakpoints(self):
        sent = self._sent([_Tool('grep'), _Tool('read')])
        self.assertEqual(
            sent['system'], [{'type': 'text', 'text': 's', 'cache_control': {'type': 'ephemeral'}}]
        )
        self.assertEqual([t['name'] for t in sent['tools']], ['grep', 'read'])
        self.assertNotIn('cache_control', sent['tools'][0])
        self.assertEqual(sent['tools'][1]['cache_control'], {'type': 'ephemeral'})
        self.assertEqual(sent['cache_control'], {'type': 'ephemeral'})

    def test_no_tools_places_no_tool_marker(self):
        self.assertEqual(self._sent([])['tools'], [])
