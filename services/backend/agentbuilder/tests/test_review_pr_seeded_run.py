"""The seeded "Review PR" graph, run whole, on an API key and on a Claude subscription.

Found by a real run: `group` and the three lenses succeeded and "Mark agreements" then
failed on both ways of paying, whatever the model replied. Its skill declares
`findings[]` whose ITEMS carry a `summary`; the empty-answer check read that name off the
top of the reply, where a list-shaped reply never has it.

The model is scripted by which skill the request carries, with the shapes the real run
recorded (the lens's `{summary, findings[{body, path, line, …}]}`, a 9-token empty reply).

    infra/scripts/backend_tests_sqlite.sh agentbuilder.tests.test_review_pr_seeded_run
"""

import json
import types
from unittest.mock import patch

from django.test import SimpleTestCase, tag

from devtools.credresolve import write_secret
from devtools.tests.test_subscription_llm import KEY, FakeSession, _OnTheSubscription

from .. import exec_agent_shaped
from ..default_skills import ensure_default_skills
from ..default_workflows import ensure_default_workflows
from ..models import NodeRun, WorkflowRun
from ..run_builder import run_definition
from .test_agent_tools import _reply, _text

_DIFF = (
    'diff --git a/calc.py b/calc.py\nindex 6dd3ae0..cc56c3f 100644\n--- a/calc.py\n'
    '+++ b/calc.py\n@@ -4,3 +4,8 @@\n def add(a, b):\n     return a + b\n+\n+\n'
    '+def divide(a, b):\n+    return a / b\n'
    'diff --git a/test_calc.py b/test_calc.py\nindex d509f32..a251914 100644\n'
    '--- a/test_calc.py\n+++ b/test_calc.py\n@@ -1,2 +1,6 @@\n from calc import add\n+\n+\n'
    '+def test_divide():\n+    assert divide(10, 2) == 5.0\n'
)
_GROUPS = {
    'groups': [{'name': 'calculator', 'files': ['calc.py', 'test_calc.py'], 'rationale': 'one'}],
    'left_out': [],
}
_LENS_FINDING = {
    'summary': 'divide has no guard for zero.',
    'findings': [
        {
            'body': 'divide(a, b) performs a / b with no guard for b == 0.',
            'path': 'calc.py',
            'line': 8,
            'severity': 'info',
            'title': 'divide propagates ZeroDivisionError',
        }
    ],
}
_LENS_CLEAN = {'summary': 'No issues found.', 'findings': []}
_AGREED = {
    'findings': [
        {
            'file': 'calc.py',
            'line': 8,
            'title': 'divide propagates ZeroDivisionError',
            'summary': 'divide(a, b) performs a / b with no guard for b == 0.',
            'failure_scenario': 'divide(5, 0) raises',
            'evidence': 'return a / b',
            'severity': 'info',
            'confidence': 'confirmed',
        }
    ],
    'agreed_by': ['correctness', 'structure'],
}
_NOTHING = {'findings': [], 'agreed_by': []}
_VERDICT = {
    'verdict': 'CONFIRMED',
    'reason': 'traced: no guard',
    'severity': 'info',
    'corrected_line': 8,
}

#: A skill's heading, in the order asked: the lens bodies never quote another skill's.
_STEPS = (
    ('# Group related files', 'group'),
    ('# Mark agreements', 'agree'),
    ('# Refute the finding', 'refute'),
    ('# Write the review summary', 'summary'),
    ('# PR Review', 'lens'),
    ('# Security Review', 'lens'),
    ('# Code Structure Review', 'lens'),
)


class _Script:
    """The model, for both transports: the reply for whichever step is asking."""

    def __init__(self, lens, agree):
        self.replies = {
            'group': _GROUPS,
            'lens': lens,
            'agree': agree,
            'refute': _VERDICT,
            'summary': {'body': 'One finding, none refuted.'},
        }
        self.asked = []

    def answer(self, request: str) -> str:
        step = next(name for heading, name in _STEPS if heading in request)
        self.asked.append(step)
        return json.dumps(self.replies[step])

    # The Anthropic SDK's surface (`client.messages.create`).
    @property
    def messages(self):
        return self

    def create(self, **kwargs):
        return _reply([_text(self.answer(json.dumps(kwargs, default=str)))])

    # The Claude CLI's (`FakeSession.script`).
    def cli(self, session):
        return self.answer(f'{session.kwargs["system"]}\n{session.prompt}')


def _connector(*_a, **_k):
    return types.SimpleNamespace(
        read_source=lambda source, params, connection=None: (
            _DIFF if source == 'pr.diff' else 'FILE BODY'
        ),
        client=types.SimpleNamespace(get_pr_meta=lambda repo, n: {'head': {'ref': 'feat/x'}}),
    )


def _states(rows):
    return {
        n: (r.status, r.error, str(r.outputs)[:300] if r.error else '') for n, r in rows.items()
    }


class _ReviewPr:
    """The three runs, the same on either way of paying. `drive(script)` is the transport."""

    def review(self, lens, agree):
        ensure_default_skills(self.project.workspace, self.project.owner)
        ensure_default_workflows(self.project)
        definition = self.project.workflow_definitions.get(name='Review PR')
        script = _Script(lens, agree)
        with patch('agentbuilder.run_builder._github_connector', _connector):
            run = self.drive(
                script,
                lambda: run_definition(
                    definition,
                    owner=self.project.owner,
                    project=self.project,
                    trigger_payload={'pr_number': 2},
                ),
            )
        return run, {nr.node_id: nr for nr in run.node_runs.all()}, script

    def test_lenses_find_and_agree_keeps_them_so_the_run_parks_at_its_gate(self):
        run, rows, script = self.review(_LENS_FINDING, _AGREED)
        self.assertEqual(run.status, WorkflowRun.Status.AWAITING_APPROVAL, _states(rows))
        self.assertEqual(rows['agree'].outputs['findings'][0]['file'], 'calc.py')
        proposals = rows['gate'].outputs['proposals']
        self.assertEqual(len(proposals), 1)
        self.assertEqual((proposals[0]['path'], proposals[0]['line']), ('calc.py', 8))
        self.assertEqual(script.asked.count('agree'), 1, 'a good reply was asked for twice')

    def test_agree_returns_an_empty_list_and_the_run_ends_with_nothing_to_post(self):
        run, rows, script = self.review(_LENS_FINDING, _NOTHING)
        self.assertEqual(run.status, WorkflowRun.Status.DONE, _states(rows))
        self.assertEqual(rows['agree'].status, NodeRun.Status.DONE)
        self.assertEqual(rows['agree'].outputs['findings'], [])
        self.assertEqual(script.asked.count('agree'), 1)
        self.assertNotIn('refute', script.asked)
        self.assertEqual(rows['anyleft'].outputs['branch'], 'no')
        self.assertEqual(rows['gate'].status, NodeRun.Status.SKIPPED)

    def test_lenses_find_nothing_and_the_run_ends_with_nothing_to_post(self):
        run, rows, script = self.review(_LENS_CLEAN, _NOTHING)
        self.assertEqual(run.status, WorkflowRun.Status.DONE, _states(rows))
        self.assertEqual(rows['agree'].outputs['findings'], [])
        self.assertEqual(rows['summary'].status, NodeRun.Status.SKIPPED)
        self.assertEqual(rows['gate'].status, NodeRun.Status.SKIPPED)


class _OnThisComputer(_OnTheSubscription):
    def setUp(self):
        super().setUp()
        self.project.github_repo = 'o/r'
        self.project.save(update_fields=['github_repo'])


@tag('desktop')
class OnAnApiKeyTests(_ReviewPr, _OnThisComputer):
    """A stored key wins over the subscription, and its lenses run side by side."""

    def drive(self, script, run):
        write_secret(self.project, 'anthropic', KEY)
        with patch('anthropic.Anthropic', return_value=script):
            got = run()
        self.assertEqual(FakeSession.made, [])
        return got


@tag('desktop')
class OnASubscriptionTests(_ReviewPr, _OnThisComputer):
    def drive(self, script, run):
        FakeSession.script = staticmethod(script.cli)
        got = run()
        self.assertTrue(FakeSession.made)
        return got


@tag('desktop')
class TheEmptyAnswerRuleTests(SimpleTestCase):
    """A list that came back empty is an answer; a declared top-level text that came back
    blank is not. Item fields are the list's business, never the reply's."""

    def test_the_rule_reads_the_declared_shape(self):
        said_nothing = exec_agent_shaped._said_nothing
        findings = ['findings[]', 'file', 'summary', 'agreed_by:text[]']
        self.assertFalse(said_nothing({'findings': [], 'agreed_by': []}, findings))
        self.assertFalse(said_nothing({'findings': [{'summary': 'x'}]}, findings))
        self.assertTrue(said_nothing({'summary': ' ', 'details': 'd'}, ['summary', 'details']))
        self.assertTrue(said_nothing({'body': ''}, ['body:markdown']))
        self.assertFalse(said_nothing({'body': 'text'}, ['body:markdown']))
        self.assertFalse(said_nothing({'verdict': ''}, ['verdict', 'reason']))
