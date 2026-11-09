"""The cloud recipe: who may read, who may write, and what is never accepted.

Run: infra/scripts/backend_tests.sh devtools
"""

import json

from django.contrib.auth.models import User
from django.test import TestCase

from ..models import Project, ProjectSetupRecipe, Workspace, WorkspaceMembership


def _recipe(status='ok'):
    return {
        'schema_version': 1,
        'system_steps': [
            {'id': 'a', 'kind': 'shell', 'argv': ['npm', 'ci'], 'because': 'package-lock.json'}
        ],
        'user_steps': [],
        'end_predicate': [{'kind': 'file_exists', 'path': 'x'}],
        'verified': {
            'status': status,
            'machine': {'os': 'darwin', 'arch': 'arm64'},
            'classifier_version': 1,
        },
    }


class SetupRecipeApiTest(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user('owner', 'owner@example.com', 'pw')
        self.mate = User.objects.create_user('mate', 'mate@example.com', 'pw')
        # Reach is purely a workspace question -- there is no owner clause in access_q, so a
        # project without a workspace is unreachable even by the person who made it. Both
        # users are active members, because D5's whole point is that teammate #2 is anyone in
        # the workspace on any day.
        self.workspace = Workspace.objects.create(name='w', slug='w', created_by=self.owner)
        for user in (self.owner, self.mate):
            WorkspaceMembership.objects.create(
                workspace=self.workspace, user=user, status=WorkspaceMembership.Status.ACTIVE
            )
        self.project = Project.objects.create(name='p', owner=self.owner, workspace=self.workspace)

    def _put(self, user, recipe):
        self.client.force_login(user)
        return self.client.put(
            f'/api/devtools/projects/{self.project.id}/setup-recipe/',
            data={'recipe': recipe},
            content_type='application/json',
        )

    def test_an_unverified_recipe_is_refused(self):
        """R370 is a property of the system, not of one screen's button."""
        resp = self._put(self.owner, _recipe(status='failed'))
        self.assertEqual(resp.status_code, 400)
        self.assertIn('seen work', resp.json()['detail'])
        self.assertFalse(ProjectSetupRecipe.objects.filter(project=self.project).exists())

    def test_a_payload_with_no_recipe_field_fails_schema_validation(self):
        # 422, not 400: the envelope is a Schema, so ninja rejects it before the route runs.
        self.client.force_login(self.owner)
        resp = self.client.put(
            f'/api/devtools/projects/{self.project.id}/setup-recipe/',
            data={},
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 422)

    def test_an_empty_recipe_is_refused_by_the_route(self):
        resp = self._put(self.owner, {})
        self.assertEqual(resp.status_code, 400)
        self.assertIn('no recipe', resp.json()['detail'])

    def test_the_owner_records(self):
        resp = self._put(self.owner, _recipe())
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body['verified_status'], 'ok')
        self.assertEqual(body['machine']['arch'], 'arm64')
        self.assertIsNone(body['proposal'])

    def test_a_teammate_read_gets_the_recorded_recipe(self):
        self._put(self.owner, _recipe())
        self.client.force_login(self.mate)
        resp = self.client.get(f'/api/devtools/projects/{self.project.id}/setup-recipe/')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()['recipe']['system_steps'][0]['argv'], ['npm', 'ci'])

    def test_a_teammate_write_becomes_a_proposal_and_does_not_touch_the_recipe(self):
        self._put(self.owner, _recipe())
        theirs = _recipe()
        theirs['system_steps'][0]['argv'] = ['pnpm', 'install', '--frozen-lockfile']
        resp = self._put(self.mate, theirs)
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body['recipe']['system_steps'][0]['argv'], ['npm', 'ci'])
        self.assertEqual(body['proposal']['recipe']['system_steps'][0]['argv'][0], 'pnpm')
        self.assertEqual(body['proposal']['by'], 'mate@example.com')

    def test_the_owner_accepts_a_proposal(self):
        self._put(self.owner, _recipe())
        theirs = _recipe()
        theirs['system_steps'][0]['argv'] = ['pnpm', 'install', '--frozen-lockfile']
        self._put(self.mate, theirs)
        self.client.force_login(self.owner)
        resp = self.client.post(f'/api/devtools/projects/{self.project.id}/setup-recipe/accept/')
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body['recipe']['system_steps'][0]['argv'][0], 'pnpm')
        self.assertIsNone(body['proposal'])

    def test_declining_keeps_the_owners_recipe(self):
        self._put(self.owner, _recipe())
        theirs = _recipe()
        theirs['system_steps'][0]['argv'] = ['pnpm', 'install']
        self._put(self.mate, theirs)
        self.client.force_login(self.owner)
        resp = self.client.post(f'/api/devtools/projects/{self.project.id}/setup-recipe/decline/')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()['recipe']['system_steps'][0]['argv'], ['npm', 'ci'])
        self.assertIsNone(resp.json()['proposal'])

    def test_a_teammate_cannot_accept_their_own_proposal(self):
        self._put(self.owner, _recipe())
        self._put(self.mate, _recipe())
        self.client.force_login(self.mate)
        resp = self.client.post(f'/api/devtools/projects/{self.project.id}/setup-recipe/accept/')
        self.assertIn(resp.status_code, (403, 404))

    def test_a_replay_is_recorded_as_field_measurement(self):
        self._put(self.owner, _recipe())
        self.client.force_login(self.mate)
        resp = self.client.post(
            f'/api/devtools/projects/{self.project.id}/setup-recipe/replay/',
            data={'result': 'ok'},
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 200)
        replays = resp.json()['replays']
        self.assertEqual(replays[-1]['user'], 'mate@example.com')
        self.assertEqual(replays[-1]['result'], 'ok')

    def test_a_project_with_no_recipe_answers_never_rather_than_404(self):
        self.client.force_login(self.owner)
        resp = self.client.get(f'/api/devtools/projects/{self.project.id}/setup-recipe/')
        self.assertEqual(resp.status_code, 200)
        self.assertIsNone(resp.json()['recipe'])
        self.assertEqual(resp.json()['verified_status'], 'never')


class OwnershipAndEvidenceTest(TestCase):
    """Two ways the cloud row accepted something it should not have."""

    def setUp(self):
        self.owner = User.objects.create_user(
            username='owner2', email='owner2@example.test', password='x'
        )
        self.mate = User.objects.create_user(
            username='mate2', email='mate2@example.test', password='x'
        )
        self.workspace = Workspace.objects.create(name='w2', slug='w2', created_by=self.owner)
        for user in (self.owner, self.mate):
            WorkspaceMembership.objects.create(
                workspace=self.workspace, user=user, status=WorkspaceMembership.Status.ACTIVE
            )
        self.project = Project.objects.create(name='p2', owner=self.owner, workspace=self.workspace)

    def _put(self, user, recipe):
        self.client.force_login(user)
        return self.client.put(
            f'/api/devtools/projects/{self.project.id}/setup-recipe/',
            data=json.dumps({'recipe': recipe}),
            content_type='application/json',
        )

    def test_a_teammates_FIRST_capture_is_a_proposal_not_the_canonical_recipe(self):
        # `get_or_create` leaves row.recipe == {} on a never-captured project, so the old
        # `and row.recipe` guard let any active workspace member write canon.
        resp = self._put(self.mate, _recipe())
        self.assertEqual(resp.status_code, 200)
        row = ProjectSetupRecipe.objects.get(project=self.project)
        self.assertEqual(row.recipe, {})
        self.assertTrue(row.proposed_recipe)
        self.assertEqual(row.proposed_by_id, self.mate.id)

    def test_a_recipe_with_no_end_predicate_is_refused_however_it_labels_itself(self):
        # `verified.status` is a field the CLIENT supplied; evidence is the end predicate.
        recipe = _recipe()
        recipe['end_predicate'] = []
        resp = self._put(self.owner, recipe)
        self.assertEqual(resp.status_code, 400)
        self.assertFalse(ProjectSetupRecipe.objects.filter(project=self.project).exists())

    def test_accepting_a_proposal_carries_its_own_machine_and_commit(self):
        self._put(self.owner, _recipe())
        proposed = _recipe()
        proposed['verified']['machine'] = {'os': 'linux', 'arch': 'x86_64'}
        proposed['verified']['commit'] = 'deadbee'
        self._put(self.mate, proposed)

        self.client.force_login(self.owner)
        resp = self.client.post(f'/api/devtools/projects/{self.project.id}/setup-recipe/accept/')
        self.assertEqual(resp.status_code, 200)
        row = ProjectSetupRecipe.objects.get(project=self.project)
        self.assertEqual(row.verified_machine, {'os': 'linux', 'arch': 'x86_64'})
        self.assertEqual(row.verified_commit, 'deadbee')
