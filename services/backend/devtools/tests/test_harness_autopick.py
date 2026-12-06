"""The first connect chooses the harness for the holder it landed on, every role on what was just
connected: a key -> its provider's first catalog model; a server -> the model its Test passed.
A harness someone set is never replaced; removing the provider leaves it as is.

    infra/scripts/backend_tests.sh devtools.tests.test_harness_autopick
"""

from unittest import mock
from urllib.parse import unquote

from django.contrib.auth.models import User
from django.test import TestCase

from .. import api, model_catalog_gen, this_computer, workspace_keys
from ..factories import builtin_harness, mkproject, workspace_for
from ..harness import autopick
from ..models import WorkspaceCredential

FIRST_OPENAI = model_catalog_gen.models_for_provider('openai')[0]


def _plane(desktop):
    return mock.patch.object(this_computer, '_desktop', return_value=desktop)


class FirstConnect(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('me', 'me@example.com', 'pw')
        self.client.force_login(self.user)
        self.ws = workspace_for(self.user)
        self.keys = f'/api/devtools/workspaces/{self.ws.id}/ai-keys/'
        vendor = mock.patch.object(workspace_keys.agent_models, 'fetch', return_value=[])
        vendor.start()
        self.addCleanup(vendor.stop)

    def put_key(self, provider='openai'):
        return self.client.put(
            self.keys, {'provider': provider, 'key': 'sk-x'}, content_type='application/json'
        )

    def test_a_team_key_on_the_varic_server_sets_the_teams_harness_and_says_so(self):
        with _plane(False):
            r = self.put_key()
        self.assertEqual(r.status_code, 200, r.content)
        self.ws.refresh_from_db()
        self.assertEqual(self.ws.harness.worker_model, FIRST_OPENAI['id'])
        self.assertEqual(
            (self.ws.harness.workspace_id, self.ws.harness.owner_id), (self.ws.id, None)
        )
        self.assertEqual(self.ws.harness.review_model, FIRST_OPENAI['id'])
        self.assertEqual(set(self.ws.harness.agent_models.values()), {FIRST_OPENAI['id']})
        self.assertEqual(unquote(r[autopick.HEADER]), FIRST_OPENAI['name'])

    def test_only_me_on_the_desktop_sets_my_harness_never_the_teams(self):
        with _plane(True):
            self.put_key()
        self.ws.refresh_from_db()
        self.assertIsNone(self.ws.harness)
        with _plane(True):
            mine = WorkspaceCredential.of(self.ws)
        self.assertEqual(mine.harness.worker_model, FIRST_OPENAI['id'])

    def test_a_harness_already_set_is_never_replaced_and_removing_the_key_leaves_it(self):
        self.ws.harness = builtin_harness('claude')
        self.ws.save()
        with _plane(False):
            r = self.put_key()
            self.assertNotIn(autopick.HEADER, r)
            self.client.delete(f'{self.keys}openai/')
        self.ws.refresh_from_db()
        self.assertEqual(self.ws.harness_id, 'claude')

    def test_a_second_connect_keeps_the_first_choice(self):
        with _plane(False):
            self.put_key('openai')
            first = type(self.ws).objects.get(pk=self.ws.pk).harness_id
            self.assertNotIn(autopick.HEADER, self.put_key('google'))
        self.assertEqual(type(self.ws).objects.get(pk=self.ws.pk).harness_id, first)

    def test_a_projects_own_key_sets_the_projects_harness_when_it_has_none(self):
        project = mkproject(name='P', owner=self.user)
        project.harness = None
        project.save(update_fields=['harness'])
        url = f'/api/devtools/projects/{project.id}/credentials/'
        with mock.patch.object(api, '_revalidate_credential'):
            self.client.put(
                url, {'provider_keys': {'openai': 'sk-p'}}, content_type='application/json'
            )
        project.refresh_from_db()
        self.assertEqual(project.harness.worker_model, FIRST_OPENAI['id'])
        set_one = mkproject(name='Q', owner=self.user)
        with mock.patch.object(api, '_revalidate_credential'):
            self.client.put(f'/api/devtools/projects/{set_one.id}/credentials/', {'provider_keys': {'openai': 'sk-p'}},
                            content_type='application/json')  # fmt: skip
        set_one.refresh_from_db()
        self.assertEqual(set_one.harness_id, 'claude')


class AMemberOfTheTeam(TestCase):
    """Any member may change the team's KEYS, and the harness their first connect chooses is the
    TEAM's (`harness/scope.py`), never a private one; a gateway, which lists no model, sets none."""

    def setUp(self):
        from ..models import WorkspaceMembership

        owner = User.objects.create_user('o', 'o@example.com', 'pw')
        self.ws = workspace_for(owner)
        self.member = User.objects.create_user('mem', 'mem@example.com', 'pw')
        WorkspaceMembership.objects.create(workspace=self.ws, user=self.member,
            role=WorkspaceMembership.Role.MEMBER, status=WorkspaceMembership.Status.ACTIVE)  # fmt: skip
        self.client.force_login(self.member)
        vendor = mock.patch.object(workspace_keys.agent_models, 'fetch', return_value=[])
        vendor.start()
        self.addCleanup(vendor.stop)

    def test_a_members_key_sets_a_team_harness_never_a_private_one(self):
        with _plane(False):
            r = self.client.put(f'/api/devtools/workspaces/{self.ws.id}/ai-keys/', {'provider': 'openai', 'key': 'sk-x'},
                                content_type='application/json')  # fmt: skip
        self.ws.refresh_from_db()
        chosen = self.ws.harness
        self.assertEqual((chosen.workspace_id, chosen.owner_id), (self.ws.id, None))
        self.assertEqual(chosen.worker_model, FIRST_OPENAI['id'])
        self.assertEqual(unquote(r[autopick.HEADER]), FIRST_OPENAI['name'])

    def test_a_gateway_lists_no_model_so_nothing_is_picked_for_it(self):
        with _plane(False), mock.patch.object(workspace_keys.vendor_keys, 'check', return_value={'ok': True}):  # fmt: skip
            r = self.client.put(f'/api/devtools/workspaces/{self.ws.id}/ai-keys/', {'provider': 'openrouter', 'key': 'sk-or-x'},
                                content_type='application/json')  # fmt: skip
        self.ws.refresh_from_db()
        self.assertIsNone(self.ws.harness)
        self.assertNotIn(autopick.HEADER, r)


class EveryConnectPath(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('me2', 'me2@example.com', 'pw')
        self.client.force_login(self.user)
        self.ws = workspace_for(self.user)
        vendor = mock.patch.object(workspace_keys.agent_models, 'fetch', return_value=[])
        vendor.start()
        self.addCleanup(vendor.stop)

    def _project(self):
        project = mkproject(name='P', owner=self.user, execution_mode='local')
        project.harness = None
        project.save(update_fields=['harness'])
        return project

    def _creds(self, project, body):
        with mock.patch.object(api, '_revalidate_credential'):
            return self.client.put(
                f'/api/devtools/projects/{project.id}/credentials/',
                body,
                content_type='application/json',
            )

    def test_an_anthropic_entry_in_provider_keys_is_never_stored_so_never_picked(self):
        project = self._project()
        self._creds(project, {'provider_keys': {'anthropic': 'sk-ant-x', 'openai': 'sk-p'}})
        project.refresh_from_db()
        self.assertEqual(project.harness.worker_model, FIRST_OPENAI['id'])

    def test_a_claude_key_on_its_own_field_picks_claude(self):
        project = self._project()
        self._creds(project, {'anthropic_key': 'sk-ant-api03-x'})
        project.refresh_from_db()
        self.assertEqual(
            project.harness.worker_model,
            model_catalog_gen.models_for_provider('anthropic')[0]['id'],
        )

    def test_the_wizards_several_keys_at_once_pick_from_the_first(self):
        with _plane(False):
            self.client.put(f'/api/devtools/workspaces/{self.ws.id}/ai-keys/', {'keys': {'google': 'g', 'openai': 'o'}},
                            content_type='application/json')  # fmt: skip
        self.ws.refresh_from_db()
        self.assertEqual(
            self.ws.harness.worker_model, model_catalog_gen.models_for_provider('google')[0]['id']
        )

    def test_a_finished_chatgpt_sign_in_picks_openai_for_its_holder(self):
        from .. import agents_chatgpt

        project = self._project()
        with mock.patch.object(agents_chatgpt, 'status', return_value={'state': 'pending'}):
            self.client.get(f'/api/agents/chatgpt/login/x/?project_id={project.id}')
        project.refresh_from_db()
        self.assertIsNone(project.harness, 'not done yet')
        with mock.patch.object(agents_chatgpt, 'status', return_value={'state': 'done'}):
            self.client.get(f'/api/agents/chatgpt/login/x/?project_id={project.id}')
        project.refresh_from_db()
        self.assertEqual(project.harness.worker_model, FIRST_OPENAI['id'])
        with (
            _plane(False),
            mock.patch.object(agents_chatgpt, 'status', return_value={'state': 'done'}),
        ):
            self.client.get(f'/api/devtools/workspaces/{self.ws.id}/chatgpt/login/x/')
        self.ws.refresh_from_db()
        self.assertEqual(self.ws.harness.worker_model, FIRST_OPENAI['id'])


class ServerModel(TestCase):
    STORED = {
        'models': ['x', 'q'],
        'checks': {'v': 2, 'models': {'q': {'verdict': 'ready'}, 'x': {'verdict': 'failed'}}},
    }

    def test_the_model_its_test_passed_first_else_the_first_that_passed(self):
        self.assertEqual(autopick.model_for('endpoint', self.STORED, 'q'), ('endpoint/q', 'q'))
        self.assertEqual(autopick.model_for('endpoint', self.STORED, 'x'), ('endpoint/q', 'q'))
        self.assertEqual(
            autopick.model_for('endpoint', {'models': ['x'], 'checks': {}}, 'x'), ('', '')
        )

    def test_a_key_or_sign_in_runs_its_providers_first_catalog_model(self):
        self.assertEqual(autopick.model_for('openai')[0], FIRST_OPENAI['id'])
        self.assertEqual(autopick.model_for('chatgpt')[0], FIRST_OPENAI['id'])
        self.assertEqual(
            autopick.model_for('subscription')[0],
            model_catalog_gen.models_for_provider('anthropic')[0]['id'],
        )


class ShortName(TestCase):
    """THE rule both planes read (`harness/short_names.json`); the page's test runs the same file."""

    def test_a_servers_id_reads_short_and_two_alike_read_in_full(self):
        for full, short in autopick.RULE['vectors']:
            self.assertEqual(autopick.short_name(full), short, full)
        for ids, shown in autopick.RULE['collisions']:
            self.assertEqual([autopick.short_names(ids)[i] for i in ids], shown)

    def test_the_harness_a_server_names_follows_the_collision_rule(self):
        stored = {'models': ['a/Qwen3-8B-4bit', 'b/Qwen3-8B-8bit'],
                  'checks': {'v': 2, 'models': {'b/Qwen3-8B-8bit': {'verdict': 'ready'}}}}  # fmt: skip
        self.assertEqual(autopick.model_for('endpoint', stored, 'b/Qwen3-8B-8bit'),
                         ('endpoint/b/Qwen3-8B-8bit', 'b/Qwen3-8B-8bit'))  # fmt: skip
