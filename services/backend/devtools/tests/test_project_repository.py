"""A project picks its repository; push access is checked on pick and gates runs.

infra/scripts/backend_tests.sh devtools.tests.test_project_repository
"""

from unittest import mock

from django.contrib.auth.models import User
from django.test import TestCase

from credentials_core import Verdict

from ..api import _credential_status_out
from ..factories import give_github, host_sees, mkproject, workspace_for
from ..models import Project

ACCESS = 'devtools.code_hosts.github.repo_access'
LISTED = [{'full_name': 'Octo/Web', 'private': True, 'push': True}]
PUSH = Verdict(True, (), '')
NO_PUSH = Verdict(False, (), 'Token lacks push access to Octo/Web.', denied=True)
DOWN = Verdict(False, (), 'Could not reach GitHub (ConnectError).', unreached=True)


class Case(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('own', 'own@t.com', 'pw')
        self.client.force_login(self.user)
        self.project = mkproject(name='Todo', owner=self.user, github_repo='')
        give_github(self.project, validated=True)

    def pick(self, name='octo/web', verdict=PUSH, listed=LISTED):
        with host_sees(listed, verdict):
            return self.client.put(
                f'/api/devtools/projects/{self.project.id}/repository/',
                {'host': 'github', 'full_name': name},
                content_type='application/json',
            )


class Pick(Case):
    def test_a_repository_it_can_push_to_is_saved_in_the_hosts_casing(self):
        resp = self.pick()
        self.assertEqual(resp.status_code, 200, resp.content)
        body = resp.json()
        self.assertEqual(
            (body['host'], body['full_name'], body['state']), ('github', 'Octo/Web', 'ok')
        )
        self.assertEqual(body['web_url'], 'https://github.com/Octo/Web')
        self.project.refresh_from_db()
        self.assertEqual(self.project.repository, ('github', 'Octo/Web'))
        self.assertIsNotNone(self.project.repo_checked_at)

    def test_no_push_is_refused_and_nothing_is_saved(self):
        resp = self.pick(verdict=NO_PUSH)
        self.assertEqual(resp.status_code, 409)
        self.assertIn('can’t push', resp.json()['detail'])
        self.project.refresh_from_db()
        self.assertEqual(self.project.github_repo, '')

    def test_github_unreachable_saves_it_as_not_checked_yet(self):
        resp = self.pick(verdict=DOWN)
        self.assertEqual(resp.json()['state'], 'unchecked')
        self.project.refresh_from_db()
        self.assertIsNone(self.project.repo_checked_at)
        self.assertTrue(_credential_status_out(self.project).github_valid)

    def test_a_repository_the_connection_does_not_reach_is_404(self):
        self.assertEqual(self.pick(name='someone/else').status_code, 404)

    def test_with_no_github_connected_there_is_nothing_to_pick_from(self):
        from agentbuilder.models import Connection

        Connection.objects.filter(workspace=self.project.workspace).delete()
        self.assertEqual(self.pick().status_code, 409)

    def test_check_now_records_a_lost_repository_and_the_run_gate_reads_it(self):
        self.pick()
        self.assertTrue(_credential_status_out(self.project).github_valid)
        with mock.patch(ACCESS, return_value=NO_PUSH):
            resp = self.client.post(f'/api/devtools/projects/{self.project.id}/repository/check/')
        self.assertEqual(resp.json()['state'], 'refused')
        self.project.refresh_from_db()
        status = _credential_status_out(self.project)
        self.assertFalse(status.github_valid)
        self.assertIn('can’t push', status.last_validation_error)


class Create(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('own', 'own@t.com', 'pw')
        self.ws = workspace_for(self.user)
        self.client.force_login(self.user)
        give_github(mkproject(name='seed', owner=self.user), validated=True)

    def create(self, verdict, **body):
        with host_sees(LISTED, verdict):
            return self.client.post(
                '/api/devtools/projects/',
                {'name': 'New', 'github_repo': 'octo/web', 'workspace_id': self.ws.id, **body},
                content_type='application/json',
            )

    def test_the_server_checks_push_and_refuses_without_it(self):
        resp = self.create(NO_PUSH)
        self.assertEqual(resp.status_code, 409, resp.content)
        self.assertFalse(Project.objects.filter(name='New').exists())

    def test_a_checked_repository_is_stored_with_its_host(self):
        resp = self.create(PUSH)
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json()['repo_host'], 'github')
        project = Project.objects.get(name='New')
        self.assertIsNotNone(project.repo_checked_at)

    def test_unreached_creates_it_not_checked_yet(self):
        self.assertEqual(self.create(DOWN).status_code, 200)
        self.assertIsNone(Project.objects.get(name='New').repo_checked_at)

    def test_an_unknown_host_is_refused(self):
        self.assertEqual(self.create(PUSH, repo_host='nowhere').status_code, 404)

    def test_create_picks_from_the_same_list_as_settings(self):
        self.assertEqual(self.create(PUSH, github_repo='someone/else').status_code, 404)
        self.assertEqual(self.create(PUSH).json()['github_repo'], 'Octo/Web')

    def test_with_no_github_connected_create_takes_no_repository(self):
        from agentbuilder.models import Connection

        Connection.objects.filter(workspace=self.ws).delete()
        self.assertEqual(self.create(PUSH).status_code, 409)
        self.assertFalse(Project.objects.filter(name='New').exists())


class Disconnected(Case):
    def test_a_disconnected_project_says_so_and_check_now_refuses(self):
        from ..code_hosts import workspace as hosts

        self.pick()
        hosts.disconnect(self.project.workspace, 'github')
        self.project.refresh_from_db()
        self.assertIsNone(self.project.repo_checked_at)
        url = f'/api/devtools/projects/{self.project.id}/repository/'
        body = self.client.get(url).json()
        self.assertEqual(
            (body['state'], body['error']), ('unconnected', hosts.HOSTS['github'].NOT_CONNECTED)
        )
        self.assertEqual(self.client.post(f'{url}check/').status_code, 409)

    def test_a_turned_off_connection_is_not_connected_for_a_project(self):
        from agentbuilder.models import Connection

        self.pick()
        Connection.objects.filter(workspace=self.project.workspace).update(enabled=False)
        url = f'/api/devtools/projects/{self.project.id}/repository/'
        self.assertEqual(self.client.get(url).json()['state'], 'unconnected')
        resp = self.client.post(f'{url}check/')
        self.assertEqual(resp.status_code, 409)
        self.assertIn('turned off', resp.json()['detail'])

    def test_connecting_again_rechecks_every_project(self):
        from ..code_hosts import workspace as hosts

        self.pick()
        hosts.disconnect(self.project.workspace, 'github')
        account = mock.patch('devtools.code_hosts.github.account', return_value=(PUSH, 'octo'))
        inline = mock.patch.object(hosts, '_in_background', side_effect=lambda fn, *a: fn(*a))
        with account, inline, mock.patch(ACCESS, return_value=NO_PUSH):
            with self.captureOnCommitCallbacks(execute=True):
                hosts.save_token(self.user, self.project.workspace, 'github', 'ghp_new')
        self.project.refresh_from_db()
        self.assertFalse(self.project.repo_reachable)
        self.assertIsNotNone(self.project.repo_checked_at)


class Backfill(TestCase):
    def test_a_project_with_no_repository_has_no_host(self):
        from importlib import import_module

        from django.apps import apps

        from agentbuilder.models import Connection

        user = User.objects.create_user('own', 'own@t.com', 'pw')
        bare = mkproject(name='bare', owner=user, github_repo='')
        held = mkproject(name='held', owner=user, github_repo='o/r')
        row = Connection.objects.create(
            owner=user, workspace=bare.workspace, integration='github', name='GitHub',
            public_config={'repo': 'o/default', 'validated_at': 'x'},
        )  # fmt: skip
        import_module('devtools.migrations.0207_project_repository').backfill(apps, None)
        bare.refresh_from_db()
        held.refresh_from_db()
        row.refresh_from_db()
        self.assertEqual((bare.repo_host, held.repo_host), ('', 'github'))
        self.assertEqual(row.public_config, {}, 'checks are asked again after the upgrade')

    def test_a_project_github_row_folds_into_its_workspace(self):
        from importlib import import_module

        from django.apps import apps

        from agentbuilder.models import Connection

        user = User.objects.create_user('own', 'own@t.com', 'pw')
        lone = mkproject(name='lone', owner=user)
        mine = Connection.objects.create(
            owner=user, project=lone, workspace=None, integration='github', name='GitHub'
        )
        other = mkproject(name='other', owner=User.objects.create_user('o2', 'o2@t.com', 'pw'))
        Connection.objects.create(
            owner=other.owner, workspace=other.workspace, integration='github', name='GitHub'
        )
        dup = Connection.objects.create(
            owner=other.owner, project=other, workspace=other.workspace, integration='github',
            name='GitHub',
        )  # fmt: skip
        import_module('devtools.migrations.0207_project_repository').backfill(apps, None)
        mine.refresh_from_db()
        self.assertEqual((mine.project_id, mine.workspace_id), (None, lone.workspace_id))
        self.assertFalse(Connection.objects.filter(pk=dup.pk).exists())
