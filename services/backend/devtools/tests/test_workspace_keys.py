"""CONTRACT.md D3: one resolver for every model key -- the project's own, else its workspace's,
else nothing and the work stays queued. Never a sibling project's key."""

from unittest import mock

from django.contrib.auth.models import User
from django.test import Client, TestCase, tag

from .. import host_work, setup_models, workspace_keys
from ..credresolve import anthropic_key_for, model_key, model_keys, resolved_keys
from ..factories import attach_box, give_anthropic, mkproject, workspace_for
from ..models import HostWork, ProjectCredential, WorkspaceCredential, WorkspaceMembership


def _vendor_says_yes():
    return mock.patch.object(workspace_keys.agent_models, 'fetch', return_value=[])


class _Keys(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('owner', 'o@t.com', 'pw')
        self.ws = workspace_for(self.user)
        self.project = mkproject(name='A', owner=self.user)
        self.sibling = mkproject(name='B', owner=self.user)

    def _workspace_keys(self, **keys):
        with _vendor_says_yes():
            for provider, key in keys.items():
                workspace_keys.save(self.user, self.ws, provider, key)

    def _project_keys(self, project, **keys):
        ProjectCredential.objects.create(project=project, extra_provider_keys=keys)


@tag('desktop')
class OneResolverTest(_Keys):
    def test_the_projects_own_key_wins(self):
        self._workspace_keys(anthropic='sk-ant-ws', openai='sk-oai-ws')
        give_anthropic(self.project, key='sk-ant-own')
        self._project_keys(self.project, openai='sk-oai-own')
        self.assertEqual(anthropic_key_for(self.project), 'sk-ant-own')
        self.assertEqual(
            resolved_keys(self.project),
            {'anthropic': ('sk-ant-own', 'project'), 'openai': ('sk-oai-own', 'project')},
        )

    def test_the_workspace_key_acts_when_the_project_has_none(self):
        self._workspace_keys(anthropic='sk-ant-ws', openai='sk-oai-ws')
        self.assertEqual(anthropic_key_for(self.project), 'sk-ant-ws')
        self.assertEqual(model_key('openai', self.project), 'sk-oai-ws')
        self.assertEqual(setup_models.key_for(self.project, 'openai'), {'openai': 'sk-oai-ws'})
        self.assertEqual(resolved_keys(self.project)['openai'], ('sk-oai-ws', 'workspace'))

    def test_per_provider_a_project_key_does_not_hide_the_workspaces_other_vendors(self):
        self._workspace_keys(anthropic='sk-ant-ws')
        self._project_keys(self.project, openai='sk-oai-own')
        self.assertEqual(
            model_keys(self.project), {'anthropic': 'sk-ant-ws', 'openai': 'sk-oai-own'}
        )

    def test_work_with_no_project_spends_the_workspace_key(self):
        self._workspace_keys(anthropic='sk-ant-ws', google='g-ws')
        self.assertEqual(anthropic_key_for(None, workspace=self.ws), 'sk-ant-ws')
        self.assertEqual(
            model_keys(None, workspace=self.ws), {'anthropic': 'sk-ant-ws', 'google': 'g-ws'}
        )

    def test_a_sibling_projects_key_is_never_spent(self):
        give_anthropic(self.sibling, key='sk-ant-sibling')
        self._project_keys(self.sibling, openai='sk-oai-sibling')
        self.assertIsNone(anthropic_key_for(self.project))
        self.assertEqual(model_keys(self.project), {})
        self.assertEqual(model_keys(None, workspace=self.ws), {})

    def test_another_workspaces_key_is_never_spent(self):
        stranger = User.objects.create_user('s', 's@t.com', 'pw')
        theirs = workspace_for(stranger)
        with _vendor_says_yes():
            workspace_keys.save(stranger, theirs, 'anthropic', 'sk-ant-theirs')
        self.assertIsNone(anthropic_key_for(self.project))

    def test_nothing_anywhere_leaves_the_unit_queued_until_a_workspace_key_lands(self):
        box = attach_box(self.project)
        work = host_work.enqueue(self.project)
        self.assertIsNone(host_work.claim(box, ['setup']))
        work.refresh_from_db()
        self.assertEqual((work.state, work.error_kind), (HostWork.State.QUEUED, 'no_credential'))
        self._workspace_keys(anthropic='sk-ant-ws')
        self.assertEqual(host_work.claim(box, ['setup']).pk, work.pk)

    def test_removing_the_workspace_key_takes_it_away(self):
        self._workspace_keys(anthropic='sk-ant-ws', openai='sk-oai-ws')
        workspace_keys.remove(self.user, self.ws, 'anthropic')
        workspace_keys.remove(self.user, self.ws, 'openai')
        self.assertEqual(model_keys(self.project), {})
        self.assertEqual(WorkspaceCredential.objects.get(workspace=self.ws).extra_provider_keys, {})


class WorkspaceKeysRouteTest(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user('owner', 'o@t.com', 'pw')
        self.ws = workspace_for(self.owner)
        self.member = User.objects.create_user('member', 'm@t.com', 'pw')
        WorkspaceMembership.objects.create(workspace=self.ws, user=self.member,
                                           role=WorkspaceMembership.Role.MEMBER,
                                           status=WorkspaceMembership.Status.ACTIVE)  # fmt: skip
        self.url = f'/api/devtools/workspaces/{self.ws.id}/ai-keys/'
        self.client = Client()

    def test_any_member_manages_them_and_a_key_is_never_read_back(self):
        self.client.force_login(self.member)
        with _vendor_says_yes():
            r = self.client.put(self.url, data={'provider': 'openai', 'key': 'sk-oai-ws'},
                                content_type='application/json')  # fmt: skip
        self.assertEqual(r.status_code, 200, r.content)
        self.assertNotIn('sk-oai-ws', r.content.decode())
        body = self.client.get(self.url).json()
        self.assertTrue(body['can_edit'])
        self.assertEqual(body['keys'], [{'provider': 'openai', 'label': 'OpenAI'}])
        self.assertEqual(self.client.delete(f'{self.url}openai/').status_code, 200)
        self.assertEqual(self.client.get(self.url).json()['keys'], [])

    def test_a_stranger_is_refused(self):
        stranger = User.objects.create_user('s', 's@t.com', 'pw')
        self.client.force_login(stranger)
        self.assertEqual(self.client.get(self.url).status_code, 403)
        r = self.client.put(self.url, data={'provider': 'openai', 'key': 'x'},
                            content_type='application/json')  # fmt: skip
        self.assertEqual(r.status_code, 403)


@tag('desktop')
class HeldVendorsTest(_Keys):
    """M2: every key that acts for a project is held there, and a key added later never moves
    the provider its chosen model runs on."""

    def _vendor(self):
        from ..credresolve import held_providers

        self.project.refresh_from_db()
        return sorted(held_providers(self.project))

    def test_an_openai_project_stays_openai_when_the_workspace_adds_anthropic(self):
        from .. import ai_model
        from ..factories import vendor_model

        self.project.model = vendor_model('openai')
        self.project.save(update_fields=['model'])
        self._project_keys(self.project, openai='sk-oai-own')
        self.assertEqual(ai_model.providers(self.project), {'openai'})
        self._workspace_keys(anthropic='sk-ant-ws')
        self.project.refresh_from_db()
        self.assertEqual(ai_model.providers(self.project), {'openai'})

    def test_a_project_holding_no_key_holds_the_workspaces(self):
        self._workspace_keys(anthropic='sk-ant-ws', openai='sk-oai-ws')
        self.assertEqual(self._vendor(), ['anthropic', 'openai'])

    def test_a_project_on_workspace_ai_holds_the_workspaces(self):
        self._project_keys(self.project, openai='sk-oai-own')
        self._workspace_keys(anthropic='sk-ant-ws')
        self.project.ai_source = 'workspace'
        self.project.save(update_fields=['ai_source'])
        self.assertEqual(self._vendor(), ['anthropic'])
