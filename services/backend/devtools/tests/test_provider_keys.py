"""Whose key work would spend (`GET /providers/` `key`: team, mine or the project's, its
recognisable ends, whether its vendor refused it), and the workspace key check: a gateway's
key is asked of the gateway's key endpoint, since its model listing is public.

    infra/scripts/backend_tests_sqlite.sh devtools.tests.test_provider_keys
"""

from datetime import timedelta
from unittest import mock

import httpx
from django.contrib.auth.models import User
from django.test import TestCase, override_settings, tag
from django.utils import timezone

from .. import providers, team_link, workspace_keys
from ..credresolve import resolved_keys
from ..factories import mkproject, workspace_for
from ..models import Project, ProjectCredential, WorkspaceCredential

DESKTOP = {'PERSONAL_LOGINS_STORE': True, 'MODEL_ACCESS_SUBSCRIPTION_STORE': True}
HOSTED = {'PERSONAL_LOGINS_STORE': False, 'MODEL_ACCESS_SUBSCRIPTION_STORE': False}
KEY = 'sk-or-v1-0123456789abcd'
PASS = 'vmp_' + 'p' * 40
NONE = {'whose': None, 'tail': None, 'refused': False}


def _vendor(status=200):
    """The vendor's answer to a key check; an exception for a network that fails."""
    answer = status if isinstance(status, Exception) else httpx.Response(status)
    return mock.patch.object(workspace_keys.vendor_keys.httpx, 'get', side_effect=[answer])


def _shown():
    """The view with every registry provider shown, the gateway included."""
    return mock.patch.object(providers, 'visible', lambda: list(providers.REGISTRY))


class _Scope(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('o', 'o@t.com', 'pw')
        self.ws = workspace_for(self.user)
        self.client.force_login(self.user)
        self.url = f'/api/devtools/workspaces/{self.ws.id}/ai-keys/'

    def _keys(self, **query):
        with _shown():
            view = self.client.get('/api/devtools/providers/', query).json()
        return {p['id']: p.get('key') for p in view['providers']}

    def _save(self, key=KEY, status=200):
        with _vendor(status) as get:
            r = self.client.put(
                self.url, {'provider': 'openrouter', 'key': key}, content_type='application/json'
            )
        return r, get

    def _check_now(self, status):
        with _vendor(status):
            return self.client.post(f'{self.url}openrouter/check/')


@tag('desktop')
class WhoseKeyTest(_Scope):
    @override_settings(**HOSTED)
    def test_nothing_held_is_no_key_and_a_server_has_none_to_describe(self):
        keys = self._keys(workspace_id=self.ws.id)
        self.assertEqual(keys['openrouter'], NONE)
        self.assertEqual(keys['openai'], NONE)
        self.assertIsNone(keys['endpoint'])  # connects with a server, never a key
        with _shown():
            unscoped = self.client.get('/api/devtools/providers/').json()['providers']
        self.assertNotIn('key', unscoped[0])

    @override_settings(**HOSTED)
    def test_on_the_server_the_workspaces_key_is_the_teams(self):
        self._save()
        project = mkproject(name='P', owner=self.user, execution_mode='cloud')
        want = {'whose': 'team', 'tail': 'sk-or-…abcd', 'refused': False}
        self.assertEqual(self._keys(workspace_id=self.ws.id)['openrouter'], want)
        self.assertEqual(self._keys(project_id=project.id)['openrouter'], want)

    @override_settings(**DESKTOP)
    def test_on_this_computer_the_workspaces_key_is_mine(self):
        self._save()
        self.assertEqual(
            self._keys(workspace_id=self.ws.id)['openrouter'],
            {'whose': 'mine', 'tail': 'sk-or-…abcd', 'refused': False},
        )

    @override_settings(**HOSTED)
    def test_a_projects_own_key_wins_and_is_the_projects(self):
        self._save()
        project = mkproject(name='P', owner=self.user, execution_mode='cloud')
        ProjectCredential.objects.create(
            project=project,
            extra_provider_keys={'openrouter': 'sk-or-v1-project-own-wxyz'},
            provider_checks={'openrouter': {'ok': False, 'at': 'now', 'error': '401'}},
        )
        self.assertEqual(
            self._keys(project_id=project.id)['openrouter'],
            {'whose': 'project', 'tail': 'sk-or-…wxyz', 'refused': True},
        )
        # The workspace's own key is untouched by the project's refusal.
        self.assertFalse(self._keys(workspace_id=self.ws.id)['openrouter']['refused'])

    @override_settings(**DESKTOP, VARIC_HOST_TOKEN='h' * 64)
    def test_a_team_key_spent_through_varic_has_no_tail_here(self):
        team_link.forget()
        self.addCleanup(team_link.forget)
        team_link.push(
            {'id': 7, 'name': 'Acme'},
            {'token': PASS, 'prefix': PASS[:12], 'vendors': ['openrouter'],
             'base_urls': {'openrouter': 'https://varic.example/llm/openrouter/v1'},
             'expires_at': timezone.now() + timedelta(hours=1)},
            '',
        )  # fmt: skip
        project = mkproject(name='L', owner=self.user, execution_mode='local', cloud_workspace_id=7)
        self.assertEqual(resolved_keys(project)['openrouter'], (PASS, 'team'))
        key = self._keys(project_id=project.id)['openrouter']
        self.assertEqual(key, {'whose': 'team', 'tail': None, 'refused': False})

    @override_settings(**HOSTED)
    def test_the_key_itself_is_never_in_the_answer(self):
        self._save()
        with _shown():
            body = self.client.get('/api/devtools/providers/', {'workspace_id': self.ws.id})
        self.assertNotIn(KEY, body.content.decode())
        self.assertNotIn(KEY[6:-4], body.content.decode())


@tag('desktop')
class ProjectKeySaveTest(_Scope):
    """A project's own gateway key is asked of the gateway before it is kept, as the
    workspace's is: one it refuses would read as connected and hide a good workspace key."""

    def setUp(self):
        super().setUp()
        self.project = mkproject(name='P', owner=self.user, github_repo='o/r')

    def _put(self, key=KEY, status=200):
        with _vendor(status) as get:
            r = self.client.put(
                f'/api/devtools/projects/{self.project.id}/credentials/',
                {'provider_keys': {'openrouter': key}}, content_type='application/json',
            )  # fmt: skip
        return r, get

    def _held(self):
        cred = ProjectCredential.objects.filter(project=self.project).first()
        return (cred.extra_provider_keys if cred else {}).get('openrouter', '')

    def test_a_good_key_is_asked_of_the_key_endpoint_and_kept(self):
        r, get = self._put()
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(get.call_args.args, ('https://openrouter.ai/api/v1/key',))
        self.assertEqual(self._held(), KEY)

    def test_a_key_the_vendor_refuses_is_refused_by_name_and_nothing_is_kept(self):
        for status in (401, 403):
            r, _ = self._put('sk-or-v1-wrong-wrong-wrong', status)
            self.assertEqual(r.status_code, 400, r.content)
            self.assertEqual(r.json()['detail'], 'OpenRouter refused that key.')
            self.assertEqual(self._held(), '')

    def test_a_vendor_that_cannot_be_reached_does_not_block_the_save(self):
        for status in (httpx.ConnectError('down'), 500):
            r, _ = self._put(status=status)
            self.assertEqual(r.status_code, 200, r.content)
            self.assertEqual(self._held(), KEY)

    def test_removing_the_key_asks_nobody(self):
        self._put()
        r, get = self._put('')
        self.assertEqual(r.status_code, 200, r.content)
        get.assert_not_called()
        self.assertEqual(self._held(), '')

    def _create(self, key, status):
        with _vendor(status):
            return self.client.post(
                '/api/devtools/projects/',
                {'name': 'New', 'github_repo': 'o/new', 'execution_mode': 'cloud',
                 'provider_keys': {'openrouter': key}}, content_type='application/json',
            )  # fmt: skip

    def test_a_key_the_vendor_refuses_at_create_is_refused_and_no_project_is_made(self):
        r = self._create('sk-or-v1-wrong-wrong-wrong', 401)
        self.assertEqual(r.status_code, 400, r.content)
        self.assertEqual(r.json()['detail'], 'OpenRouter refused that key.')
        self.assertFalse(Project.objects.filter(name='New').exists())

    def test_a_good_key_at_create_is_kept_on_the_new_project(self):
        r = self._create(KEY, 200)
        self.assertEqual(r.status_code, 200, r.content)
        self.project = Project.objects.get(name='New')
        self.assertEqual(self._held(), KEY)


@tag('desktop')
@override_settings(**HOSTED)
class WorkspaceKeyCheckTest(_Scope):
    def _held(self):
        return resolved_keys(None, workspace=self.ws).get('openrouter', ('', ''))[0]

    def test_a_good_key_is_asked_of_the_key_endpoint_and_kept(self):
        r, get = self._save()
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(get.call_args.args, ('https://openrouter.ai/api/v1/key',))
        self.assertEqual(get.call_args.kwargs['headers'], {'Authorization': f'Bearer {KEY}'})
        self.assertEqual(self._held(), KEY)

    def test_a_bad_key_is_refused_by_name_and_not_kept(self):
        for status in (401, 403):
            r, _ = self._save('sk-or-v1-wrong-wrong-wrong', status)
            self.assertEqual(r.status_code, 400)
            self.assertEqual(r.json()['detail'], 'OpenRouter refused that key.')
            self.assertEqual(self._held(), '')

    def test_a_vendor_that_cannot_be_reached_does_not_block_the_save(self):
        for status in (httpx.ConnectError('down'), 500):
            r, _ = self._save(status=status)
            self.assertEqual(r.status_code, 200, r.content)
            self.assertEqual(self._held(), KEY)
            self.assertFalse(self._keys(workspace_id=self.ws.id)['openrouter']['refused'])

    def test_check_now_marks_a_key_its_vendor_refuses_until_it_is_replaced(self):
        self._save()
        r = self._check_now(401)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertIs(r.json()['ok'], False)
        self.assertTrue(self._keys(workspace_id=self.ws.id)['openrouter']['refused'])
        self.assertEqual(self._held(), KEY)  # refused, still the key that would be spent
        self._save('sk-or-v1-a-replacement-9876')
        self.assertEqual(
            self._keys(workspace_id=self.ws.id)['openrouter'],
            {'whose': 'team', 'tail': 'sk-or-…9876', 'refused': False},
        )

    def test_check_now_that_passes_or_cannot_reach_the_vendor_refuses_nothing(self):
        self._save()
        self.assertIs(self._check_now(200).json()['ok'], True)
        self.assertIsNone(self._check_now(httpx.ConnectError('down')).json()['ok'])
        self.assertFalse(self._keys(workspace_id=self.ws.id)['openrouter']['refused'])

    def test_a_key_replaced_while_the_old_one_was_being_checked_is_not_marked_refused(self):
        self._save()

        def replaced_meanwhile(_provider, _key):
            workspace_keys.write(self.user, self.ws, 'openrouter', 'sk-or-v1-a-replacement-9876')
            return {
                'ok': False,
                'at': '2026-12-06T00:00:00Z',
                'error': '401 — key revoked or wrong',
            }

        with mock.patch.object(workspace_keys.vendor_keys, 'check', side_effect=replaced_meanwhile):
            r = self.client.post(f'{self.url}openrouter/check/')
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(
            self._keys(workspace_id=self.ws.id)['openrouter'],
            {'whose': 'team', 'tail': 'sk-or-…9876', 'refused': False},
        )

        self._save()
        self._check_now(401)
        self.client.delete(f'{self.url}openrouter/')
        self.assertEqual(WorkspaceCredential.objects.get(workspace=self.ws).provider_checks, {})
        self.assertEqual(self._keys(workspace_id=self.ws.id)['openrouter'], NONE)

    def test_check_now_needs_a_key_of_the_workspaces_own_and_a_member(self):
        self.assertEqual(self._check_now(200).status_code, 400)
        self._save()
        self.client.force_login(User.objects.create_user('x', 'x@t.com', 'pw'))
        self.assertEqual(self._check_now(200).status_code, 403)
