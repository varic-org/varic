"""Skills are the workspace's: listed and made there, seeded once per workspace (not once per
project), seen by the workflow steps of every project in it, and kept when a project goes.

Run:
    infra/scripts/backend_tests.sh agentbuilder.tests.test_workspace_skills
    infra/scripts/backend_tests_sqlite.sh agentbuilder.tests.test_workspace_skills
"""

from collections import Counter

from django.contrib.auth.models import User
from django.test import TestCase, tag

from devtools.factories import mkproject, workspace_for

from ..default_skills import DEFAULT_SKILLS
from ..models import Skill
from ..rb_shapes import _skill_bodies

BASE = '/api/agent/workflow/skills/'


@tag('desktop')
class WorkspaceSkillTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('sk', 'sk@t.com', 'pw')
        self.ws = workspace_for(self.user)
        self.one = mkproject(name='One', owner=self.user)
        self.two = mkproject(name='Two', owner=self.user)
        self.client.force_login(self.user)

    def names(self, **params):
        r = self.client.get(BASE, params)
        self.assertEqual(r.status_code, 200, r.content)
        return Counter(row['name'] for row in r.json())

    def test_the_defaults_are_seeded_once_per_workspace(self):
        once = Counter(s['name'] for s in DEFAULT_SKILLS)
        self.assertEqual(self.names(project_id=self.one.id), once)
        self.assertEqual(self.names(project_id=self.two.id), once)
        self.assertEqual(self.names(), once)
        self.assertEqual(Skill.objects.count(), len(DEFAULT_SKILLS))
        self.assertFalse(Skill.objects.filter(project__isnull=False).exists())

    def test_a_skill_made_at_the_workspace_is_listed_from_every_project(self):
        r = self.client.post(
            BASE, {'name': 'House rules', 'body': 'ours'}, content_type='application/json'
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(Skill.objects.get(pk=r.json()['id']).workspace_id, self.ws.id)
        self.assertIn('House rules', self.names(project_id=self.two.id))
        self.assertIn('House rules', self.names(workspace_id=self.ws.id))

    def test_a_workflow_step_in_any_project_reads_it(self):
        made_in_one = Skill.objects.create(owner=self.user, project=self.one, name='A', body='a')
        loose = Skill.objects.create(owner=self.user, workspace=self.ws, name='B', body='b')
        self.assertEqual(made_in_one.workspace_id, self.ws.id)
        self.assertEqual(
            _skill_bodies(self.two, [made_in_one.id, loose.id]), ['## A\na', '## B\nb']
        )

    def test_another_workspace_neither_sees_nor_changes_it(self):
        mine = Skill.objects.create(owner=self.user, workspace=self.ws, name='Mine', body='x')
        other = User.objects.create_user('o', 'o@t.com', 'pw')
        theirs = mkproject(name='Theirs', owner=other)
        self.client.force_login(other)
        self.assertNotIn('Mine', self.names())
        self.assertEqual(_skill_bodies(theirs, [mine.id]), [])
        body = {'name': 'Taken', 'body': ''}
        self.assertEqual(
            self.client.put(f'{BASE}{mine.id}/', body, content_type='application/json').status_code,
            404,
        )
        self.assertEqual(self.client.delete(f'{BASE}{mine.id}/').status_code, 404)
        self.assertEqual(self.client.get(BASE, {'workspace_id': self.ws.id}).status_code, 403)

    def test_deleting_the_project_it_was_made_in_keeps_it(self):
        made = Skill.objects.create(owner=self.user, project=self.one, name='A', body='a')
        self.one.delete()
        made.refresh_from_db()
        self.assertEqual((made.project_id, made.workspace_id), (None, self.ws.id))

    def test_a_skill_of_a_project_in_no_workspace_goes_to_its_authors(self):
        from importlib import import_module

        from django.apps import apps

        from devtools.models import Project

        legacy = mkproject(name='Old', owner=self.user)
        Project.objects.filter(pk=legacy.pk).update(workspace=None)
        skill = Skill.objects.create(owner=self.user, project=legacy, name='Legacy', body='b')
        import_module('agentbuilder.migrations.0022_skill_workspace').fill_workspace(apps, None)
        skill.refresh_from_db()
        self.assertEqual(skill.workspace_id, self.ws.id)
        self.assertIn('Legacy', self.names())
        r = self.client.delete(f'{BASE}{skill.id}/')
        self.assertIn(r.status_code, (200, 204), r.content)
        self.assertFalse(Skill.objects.filter(pk=skill.pk).exists())

    def test_a_project_in_no_workspace_is_not_seeded_twice(self):
        from importlib import import_module

        from django.apps import apps

        from devtools.models import Project

        from ..default_skills import ensure_default_skills
        from ..models_config import skills_for

        legacy = mkproject(name='Old', owner=self.user)
        Project.objects.filter(pk=legacy.pk).update(workspace=None)
        legacy.refresh_from_db()
        for s in DEFAULT_SKILLS:
            Skill.objects.create(owner=self.user, project=legacy, name=s['name'], body='edited')
        import_module('agentbuilder.migrations.0022_skill_workspace').fill_workspace(apps, None)
        self.assertEqual(ensure_default_skills(None, self.user, legacy), 0)
        names = Counter(skills_for(legacy).values_list('name', flat=True))
        self.assertEqual(names, Counter(s['name'] for s in DEFAULT_SKILLS))
