"""Predefined system workflows auto-materialize (Active, non-deletable) in EVERY project on
list view, with no backfill."""

from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import Client, TestCase

from ..default_workflows import (
    DEBUG_LANE_KEY,
    FIX_PR_COMMENTS_KEY,
    POINTER_KEY,
    PR_REVIEW_KEY,
    ensure_default_workflows,
)
from ..fixtures import project_for
from ..models import Connection, Skill, WorkflowDefinition, skills_for
from ..run_builder import _anthropic_key

BASE = '/api/agent/workflow'


class EnsureDefaultsTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(username='dev', password='pw')
        self.project = project_for(self.user, name='p')

    def test_all_defaults_materialize_without_any_connection(self):
        # Every default ships in every project, ungated.
        defaults = ensure_default_workflows(self.project)
        self.assertEqual(
            [d.seed_key for d in defaults],
            [PR_REVIEW_KEY, FIX_PR_COMMENTS_KEY, POINTER_KEY, DEBUG_LANE_KEY],
        )
        for d in defaults:
            self.assertEqual(d.kind, WorkflowDefinition.Kind.DEFAULT)
            self.assertTrue(d.is_active)
            self.assertFalse(d.deletable)
            self.assertEqual(d.owner, self.project.owner)

    def test_every_step_gets_its_OWN_rubric(self):
        """Shipping `skills: '[]'` meant every default PR review ran with no rubric at
        all. Then it ran with the SAME rubric on every step, which is the same defect one
        level up: three lenses that share a brief are one lens billed three times.

        Each step names the project's own row for the skill its template asked for."""
        import json

        from ..default_workflows import _GROUPING, _LENSES, _PIPELINE

        defaults = ensure_default_workflows(self.project)
        pr = next(d for d in defaults if d.seed_key == PR_REVIEW_KEY)
        by_id = {n['id']: n for n in pr.nodes}
        want = (
            {_GROUPING[0]: _GROUPING[2]}
            | {nid: skill for nid, _l, skill in _LENSES}
            | {nid: skill for nid, _l, skill, _s, _e in _PIPELINE}
        )
        for node_id, skill_name in want.items():
            selected = json.loads(by_id[node_id]['config']['cfg']['skills'])
            row = skills_for(self.project).get(name=skill_name)
            # Ints, not strings: the id is compared against the skill rows' numeric ids
            # in both the API and the canvas, and storing it as a string is what rendered
            # a picked skill as the literal 'Skill #25'.
            self.assertEqual(selected, [row.id], f'{node_id} should carry {skill_name!r}')
        self.assertEqual(
            len(set(want.values())),
            len(want),
            'no two steps share a rubric — that is one lens billed N times',
        )

    def test_the_seed_instruction_never_reaches_the_canvas(self):
        """`_seed_skill` names a skill for materialization to resolve. It is not node
        config, and a canvas that round-trips it would save it back as if it were."""
        defaults = ensure_default_workflows(self.project)
        pr = next(d for d in defaults if d.seed_key == PR_REVIEW_KEY)
        for n in pr.nodes:
            self.assertNotIn('_seed_skill', (n.get('config') or {}).get('cfg') or {})

    def test_a_deliberate_skill_selection_is_never_overwritten(self):
        """Seeding fills an EMPTY selection only. A user who picked their own lenses (or
        removed one to cut spend) keeps that choice across a resync."""
        import json

        ensure_default_workflows(self.project)
        d = WorkflowDefinition.objects.get(project=self.project, seed_key=PR_REVIEW_KEY)
        nodes = [dict(n) for n in d.nodes]
        for n in nodes:
            if n['id'] == 'correctness':
                n['config'] = {**n['config'], 'cfg': {**n['config']['cfg'], 'skills': '["99"]'}}
        d.nodes = nodes
        d.customized = True
        d.save(update_fields=['nodes', 'customized'])

        ensure_default_workflows(self.project, resync=True)
        d.refresh_from_db()
        lens = next(n for n in d.nodes if n['id'] == 'correctness')
        self.assertEqual(json.loads(lens['config']['cfg']['skills']), ['99'])

    def test_a_step_outside_the_review_is_not_seeded_with_a_review_rubric(self):
        """Seeding fills a skill only where the template asked for one: the debugging step
        carries its own contract and never a PR-review rubric."""
        import json

        defaults = ensure_default_workflows(self.project)
        debug = next(d for d in defaults if d.seed_key == DEBUG_LANE_KEY)
        agents = [n for n in debug.nodes if n['type'] == 'agent']
        self.assertEqual({n['id'] for n in agents}, {'investigate'})
        review_rubrics = set(
            skills_for(self.project)
            .filter(name__in=['PR Review', 'Security Review', 'Code Structure Review'])
            .values_list('id', flat=True)
        )
        selected = json.loads(agents[0]['config']['cfg'].get('skills') or '[]')
        self.assertFalse(review_rubrics & set(selected))
        self.assertEqual([Skill.objects.get(id=s).name for s in selected], ['Postmortem'])

    def test_idempotent_one_row(self):
        ensure_default_workflows(self.project)
        ensure_default_workflows(self.project)
        for key in (PR_REVIEW_KEY, FIX_PR_COMMENTS_KEY):
            self.assertEqual(
                WorkflowDefinition.objects.filter(project=self.project, seed_key=key).count(), 1
            )

    def test_does_not_clobber_user_edits(self):
        d = ensure_default_workflows(self.project)[0]
        d.nodes = [{'id': 'start', 'type': 'trigger'}]  # user trimmed the graph
        d.is_active = False
        d.save()
        again = ensure_default_workflows(self.project)[0]  # no resync
        self.assertEqual(again.id, d.id)
        self.assertEqual(again.nodes, [{'id': 'start', 'type': 'trigger'}])
        self.assertFalse(again.is_active)

    def test_resync_overwrites_graph_but_preserves_active_toggle(self):
        d = ensure_default_workflows(self.project)[0]
        d.nodes = [{'id': 'x', 'type': 'trigger'}]
        d.is_active = False
        d.save()
        again = ensure_default_workflows(self.project, resync=True)[0]
        self.assertGreater(len(again.nodes), 1)  # graph restored from template
        self.assertFalse(again.is_active)  # user's toggle untouched

    def test_resync_skips_customized(self):
        d = ensure_default_workflows(self.project)[0]
        d.nodes = [{'id': 'mine', 'type': 'trigger'}]
        d.customized = True
        d.save()
        again = ensure_default_workflows(self.project, resync=True)[0]
        self.assertEqual(again.nodes, [{'id': 'mine', 'type': 'trigger'}])  # NOT clobbered


class ListMaterializesTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(username='dev', password='pw')
        self.project = project_for(self.user, name='p')
        self.client = Client()
        self.client.force_login(self.user)

    def test_every_default_is_listed_without_any_connection(self):
        # The listing is the discovery surface: a project with nothing connected still
        # sees every card.
        rows = self.client.get(f'{BASE}/definitions/?project_id={self.project.id}').json()
        defaults = [r for r in rows if r.get('kind') == 'default']
        self.assertEqual(
            sorted(r['name'] for r in defaults),
            ['Debug a report', 'Fix PR comments', 'Review PR', 'Varic Pointer'],
        )
        for r in defaults:
            self.assertFalse(r['deletable'])
            self.assertTrue(r['is_active'])


class AnthropicKeyFallbackTests(TestCase):
    """Workflow LLM nodes spend the project's own key and nothing else: a key in this
    process's environment is the operator's and never pays for a project (R577)."""

    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(username='dev', password='pw')
        self.project = project_for(self.user, name='p')

    def test_a_key_in_the_environment_never_pays(self):
        with patch.dict('os.environ', {'ANTHROPIC_API_KEY': 'sk-global'}):
            self.assertIsNone(_anthropic_key(self.project))

    def test_project_connection_wins_over_env(self):
        c = Connection.objects.create(
            project=self.project, owner=self.user, integration='anthropic', name='a'
        )
        c.secret_config = {'api_key': 'sk-project'}
        c.save()
        with patch.dict('os.environ', {'ANTHROPIC_API_KEY': 'sk-global'}):
            self.assertEqual(_anthropic_key(self.project), 'sk-project')

    def test_none_when_no_key_anywhere(self):
        import os

        with patch.dict('os.environ', {}, clear=False):
            os.environ.pop('ANTHROPIC_API_KEY', None)
            self.assertIsNone(_anthropic_key(self.project))
