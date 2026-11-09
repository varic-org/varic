"""The agent node's model is a REQUIRED field — on write, and only on write (cloud).

Three things are proven here, and one of them matters more than the other two:

1. The shipped defaults SEED a real model. "Review PR" used to materialize with
   cfg {'skills': '[]'} — no model at all — so every review fell to the cheap
   default. That is the measured bug (FB-16: the same PR gave 0 findings on one run
   and 3 on the next).
2. Writing a definition whose agent step names no model is REJECTED with a 400 that
   names the step. The API is reachable without the builder, so this is the real
   gate; the frontend check is a courtesy.
3. **A LEGACY definition with no model STILL RUNS**, resolving the default exactly as
   it did before. Validation applies to writing a definition, never to executing one.
   Breaking someone's live PR-review workflow because a field became required later
   would be a worse bug than the one this closes — so it is asserted directly, on the
   node's real execution path, not argued for in a comment.

Hermetic: the model and GitHub are patched. Nothing here is evidence about REVIEW
QUALITY (docs/BUILDING_SMART_FEATURES.md R1) — only about which model id the engine
selects and which writes it refuses.
"""

import json
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import Client, TestCase

from devtools.factories import builtin_harness
from devtools.models import Project

from ..default_workflows import (
    DEFAULT_WORKFLOWS,
    PR_REVIEW_KEY,
    _nodes_for_seed,
    ensure_default_workflows,
)
from ..fixtures import project_for
from ..models import Connection, Skill, WorkflowDefinition, WorkflowRun
from ..review import Finding, ReviewResult
from ..run_builder import _AGENT_DEFAULT_MODEL, _AGENT_REVIEW_DEFAULT, run_definition

BASE = '/api/agent/workflow'


def _agent_nodes(nodes):
    return [n for n in nodes if n.get('type') == 'agent']


class SeededModelTests(TestCase):
    """What ships in every project must not ship the hole this change closes."""

    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(username='dev', password='pw')
        self.project = project_for(self.user, name='p')

    def test_review_pr_default_names_a_model(self):
        """The bug, directly: the shipped reviewer names the flagship."""
        ensure_default_workflows(self.project)
        d = WorkflowDefinition.objects.get(project=self.project, seed_key=PR_REVIEW_KEY)
        agents = _agent_nodes(d.nodes)
        # The seed is a PANEL now — grouping, three lenses, agreement, refutation,
        # summary — so the claim is about EVERY step, not the one that used to exist.
        self.assertGreater(len(agents), 1)
        for a in agents:
            model = a['config']['cfg']['model']
            self.assertTrue(model, f'{a["id"]} ships with no model')
            self.assertEqual(model, _AGENT_REVIEW_DEFAULT)
            # the flagship, not the cheap default that was silently running reviews
            self.assertNotEqual(model, _AGENT_DEFAULT_MODEL)

    def test_no_seeded_agent_node_ships_blank(self):
        """Every template, not just the one that was reported."""
        for tpl in DEFAULT_WORKFLOWS:
            with self.subTest(seed_key=tpl['seed_key']):
                for node in _agent_nodes(_nodes_for_seed(tpl['nodes'])):
                    self.assertTrue(
                        (node['config']['cfg'].get('model') or '').strip(),
                        f'{tpl["seed_key"]}/{node["id"]} seeds a blank model',
                    )

    def test_seeding_never_mutates_the_shared_template(self):
        """DEFAULT_WORKFLOWS is module-level: filling a cfg in place rewrites the template."""
        tpl = next(t for t in DEFAULT_WORKFLOWS if t['seed_key'] == PR_REVIEW_KEY)
        original = _agent_nodes(tpl['nodes'])[0]
        self.assertNotIn('model', original['config']['cfg'])
        seeded = _nodes_for_seed(tpl['nodes'])
        self.assertTrue(_agent_nodes(seeded)[0]['config']['cfg']['model'])
        self.assertNotIn('model', original['config']['cfg'])

    def test_an_explicit_seeded_model_is_left_alone(self):
        """The Slack lane already names 'sonnet' — seeding must not upgrade its spend."""
        nodes = [
            {'id': 'a', 'type': 'agent', 'config': {'label': 'Answer', 'cfg': {'model': 'sonnet'}}}
        ]
        self.assertEqual(_nodes_for_seed(nodes)[0]['config']['cfg']['model'], 'sonnet')


class WriteValidationTests(TestCase):
    """The backend is the gate. The builder is a courtesy."""

    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(username='dev', password='pw')
        self.project = project_for(self.user, name='p')
        self.client = Client()
        self.client.force_login(self.user)

    def _payload(self, cfg, label='Review the diff'):
        return {
            'project_id': self.project.id,
            'name': 'wf',
            'nodes': [
                {'id': 'start', 'type': 'trigger', 'config': {'label': 'Start', 'cfg': {}}},
                {'id': 'review', 'type': 'agent', 'config': {'label': label, 'cfg': cfg}},
            ],
            'edges': [{'source': 'start', 'target': 'review'}],
            'is_active': True,
        }

    def _post(self, payload):
        return self.client.post(
            f'{BASE}/definitions/', json.dumps(payload), content_type='application/json'
        )

    def _put(self, def_id, payload):
        return self.client.put(
            f'{BASE}/definitions/{def_id}/', json.dumps(payload), content_type='application/json'
        )

    def test_create_rejects_an_agent_with_no_model(self):
        """The exact cfg the shipped default carried is now a 400."""
        r = self._post(self._payload({'skills': '[]'}))
        self.assertEqual(r.status_code, 400)
        self.assertIn('Review the diff', r.json()['detail'])

    def test_create_rejects_a_blank_model(self):
        """Whitespace is not a choice."""
        self.assertEqual(self._post(self._payload({'model': '   '})).status_code, 400)

    def test_create_accepts_a_named_model(self):
        """The gate rejects the hole, not the feature."""
        r = self._post(self._payload({'model': _AGENT_REVIEW_DEFAULT}))
        self.assertEqual(r.status_code, 200)

    def test_a_legacy_alias_still_counts_as_a_choice(self):
        """'opus' is what the old three-item Select wrote — re-saving must not 400."""
        self.assertEqual(self._post(self._payload({'model': 'opus'})).status_code, 200)

    def test_update_rejects_an_agent_with_no_model(self):
        """Save-over is a write too — the blank cannot come back in through PUT."""
        did = self._post(self._payload({'model': _AGENT_REVIEW_DEFAULT})).json()['id']
        r = self._put(did, self._payload({'skills': '[]'}))
        self.assertEqual(r.status_code, 400)
        self.assertIn('Review the diff', r.json()['detail'])
        # and the stored row is untouched — a rejected write changes nothing
        d = WorkflowDefinition.objects.get(id=did)
        self.assertEqual(_agent_nodes(d.nodes)[0]['config']['cfg']['model'], _AGENT_REVIEW_DEFAULT)

    def test_the_error_names_the_node_id_when_the_label_is_blank(self):
        """Never "a node is invalid" — the user has to know WHICH one."""
        r = self._post(self._payload({}, label=''))
        self.assertEqual(r.status_code, 400)
        self.assertIn("'review'", r.json()['detail'])

    def test_a_draft_save_is_gated_too(self):
        """is_active=False is still writing a definition."""
        payload = self._payload({'skills': '[]'})
        payload['is_active'] = False
        self.assertEqual(self._post(payload).status_code, 400)

    def test_non_agent_nodes_are_untouched(self):
        """Only the agent step names a model; nothing else grew a required field."""
        r = self._post(
            {
                'project_id': self.project.id,
                'name': 'wf',
                'nodes': [
                    {'id': 'start', 'type': 'trigger', 'config': {'label': 'S', 'cfg': {}}},
                    {'id': 'c', 'type': 'llm', 'config': {'label': 'Classify', 'cfg': {}}},
                    {'id': 'g', 'type': 'gate', 'config': {'label': 'Gate', 'cfg': {}}},
                ],
                'edges': [],
                'is_active': True,
            }
        )
        self.assertEqual(r.status_code, 200)


class RegistryPrefillTests(TestCase):
    """The builder never has to present an empty picker."""

    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(username='dev', password='pw')
        self.project = project_for(self.user, name='p')
        self.client = Client()
        self.client.force_login(self.user)

    def test_registry_serves_the_agent_prefill_models(self):
        """The two run-time defaults, served so the builder pre-fills what the engine picks."""
        r = self.client.get(f'{BASE}/registry/')
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual(body['agent_default_model'], _AGENT_DEFAULT_MODEL)
        self.assertEqual(body['agent_review_model'], _AGENT_REVIEW_DEFAULT)
        # the review default is deliberately the flagship, not the cheap classifier
        self.assertNotEqual(body['agent_review_model'], body['agent_default_model'])
        self.assertTrue(body['agent_review_model'])


_DIFF = '--- a/v.py\n+++ b/v.py\n@@ -1,2 +1,3 @@\n a\n b\n+c\n'

_REVIEW = ReviewResult(
    summary='1 issue', findings=[Finding(body='IDOR', path='v.py', line=3, severity='critical')]
)


class LegacyDefinitionStillRunsTests(TestCase):
    """THE CONSTRAINT. A saved workflow whose agent node has no model must still run.

    Validation is on WRITING a definition. Nothing about execution changed, and this
    asserts it on the real path: the row is created straight through the ORM (exactly
    how every pre-existing row got there — the API would now refuse it), then RUN.
    """

    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create(username='dev')
        self.project = Project.objects.create(
            name='varic', owner=self.user, github_repo='o/r', harness=builtin_harness('claude')
        )
        Connection.objects.create(
            project=self.project,
            owner=self.user,
            integration='anthropic',
            name='a',
            secret_config={'api_key': 'x'},
        )
        # A step reviews because its SKILL declares findings, not because a `diff` key
        # arrived (BLOCKER-0). "Legacy" here means NO MODEL, which is what this class is
        # about — it was never about having no skill.
        self.lens = Skill.objects.create(
            project=self.project,
            owner=self.user,
            name='Lens',
            body='review it',
            returns=['findings[]', 'file', 'line:number', 'severity:critical|warning|info'],
        )

    def _legacy_definition(self):
        """The shape that is in the database today: cfg with skills and NO model."""
        return WorkflowDefinition.objects.create(
            owner=self.user,
            project=self.project,
            name='legacy-review',
            nodes=[
                {'id': 'start', 'type': 'trigger', 'config': {'cfg': {}}},
                {
                    'id': 'review',
                    'type': 'agent',
                    'config': {
                        'label': 'Review the diff',
                        'cfg': {'skills': json.dumps([self.lens.id])},
                    },
                },
                {'id': 'gate', 'type': 'gate', 'config': {'cfg': {}}},
            ],
            edges=[{'source': 'start', 'target': 'review'}, {'source': 'review', 'target': 'gate'}],
        )

    def test_a_model_less_definition_runs_and_resolves_the_review_default(self):
        """Runs green, parks at its gate, on the flagship — no 400, no failure, no swap."""
        d = self._legacy_definition()
        with patch('agentbuilder.run_builder._review_diff', return_value=_REVIEW) as rd:
            run = run_definition(
                d,
                owner=self.user,
                project=self.project,
                trigger_payload={'diff': _DIFF, 'repo': 'o/r', 'number': 42},
            )
        self.assertEqual(run.status, WorkflowRun.Status.AWAITING_APPROVAL)
        self.assertEqual(run.node_runs.get(node_id='review').status, 'done')
        rd.assert_called_once()
        # positional: _review_diff(call, model, instructions, skill_bodies, diff) — the
        # project default's best tier (a Claude project here: Opus), resolved per run.
        self.assertEqual(rd.call_args[0][1], 'claude-opus-4-8')

    def test_the_model_less_definition_is_still_stored_model_less(self):
        """Nothing back-fills the row behind the user's back — it runs as written."""
        d = self._legacy_definition()
        with patch('agentbuilder.run_builder._review_diff', return_value=_REVIEW):
            run_definition(
                d,
                owner=self.user,
                project=self.project,
                trigger_payload={'diff': _DIFF, 'repo': 'o/r', 'number': 42},
            )
        d.refresh_from_db()
        self.assertNotIn('model', _agent_nodes(d.nodes)[0]['config']['cfg'])
