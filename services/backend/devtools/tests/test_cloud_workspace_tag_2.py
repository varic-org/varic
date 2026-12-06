"""Rows made before their table carried the tag belong to the workspace pushed next, even when
another table was tagged long before: an Anthropic key, a model server and skills saved before
the isolation migration are the workspace's, not orphans no read can see. A row made signed
out after its table was tagged stays no workspace's.

    infra/scripts/backend_tests_sqlite.sh devtools.tests.test_cloud_workspace_tag_2
"""

from datetime import timedelta
from unittest import skipUnless

from django.db.migrations.recorder import MigrationRecorder
from django.test import override_settings, tag

from agentbuilder.models import Connection, Skill

from .. import provider_models, team_link, workspace_keys
from ..credresolve import resolved_keys
from ..factories import builtin_harness
from ..models import Project, WorkspaceCredential, WorkspaceModelUse
from .test_cloud_workspace_tag import TOKEN, _Tagged, switch_to


def _before(app, migration):
    applied = MigrationRecorder.Migration.objects.get(app=app, name=migration).applied
    return applied - timedelta(days=1)


@tag('desktop')
@skipUnless(TOKEN, 'desktop profile only')
@override_settings(BOX_RPC_TRANSPORT='inproc')
class PreTagRows(_Tagged):
    def push(self, ws):
        res = self.client_class().post(
            '/api/devtools/host/team-pass/',
            {'workspace': {'id': ws, 'name': f'W{ws}'}, 'pass': None, 'reason': 'offline'},
            content_type='application/json',
            HTTP_X_VARIC_HOST_TOKEN=TOKEN,
        )
        self.assertEqual(res.status_code, 200, res.content)

    def setUp(self):
        super().setUp()
        self.push(7)
        self.project = Project.objects.get(pk=self.create(repo_path=str(self.repo)).json()['id'])
        self.ws = self.project.workspace
        self.user = self.project.owner

    def old(self, rows, app, migration):
        rows.update(created_at=_before(app, migration))

    def test_a_key_and_skill_saved_before_their_tag_are_adopted_by_the_next_push(self):
        team_link.forget()
        workspace_keys.write(self.user, self.ws, 'anthropic', 'sk-ant-old')
        Skill.objects.create(owner=self.user, workspace=self.ws, name='Old skill')
        self.old(Connection.objects.all(), 'agentbuilder', '0025_workspace_isolation')
        self.old(Skill.objects.all(), 'agentbuilder', '0025_workspace_isolation')
        self.push(7)
        self.assertEqual(set(Connection.objects.values_list('cloud_workspace_id', flat=True)), {7})
        self.assertEqual(set(Skill.objects.values_list('cloud_workspace_id', flat=True)), {7})
        self.assertEqual(resolved_keys(None, workspace=self.ws)['anthropic'][0], 'sk-ant-old')

    def test_an_old_credential_row_merges_into_the_tagged_one(self):
        team_link.forget()
        old = WorkspaceCredential.of(self.ws, create=True)
        old.extra_provider_keys = {'openai': 'sk-old', 'google': 'g-old'}
        old.endpoint = {'base_url': 'http://old:1/v1'}
        old.save()
        self.old(WorkspaceCredential.objects.all(), 'devtools', '0177_workspace_isolation')
        switch_to(7)
        new = WorkspaceCredential.of(self.ws, create=True)
        new.extra_provider_keys = {'google': 'g-new'}
        new.endpoint = {'base_url': 'http://new:1/v1'}
        new.save()
        self.push(7)
        (row,) = WorkspaceCredential.objects.all()
        self.assertEqual(row.pk, new.pk)
        self.assertEqual(row.cloud_workspace_id, 7)
        self.assertEqual(row.extra_provider_keys, {'openai': 'sk-old', 'google': 'g-new'})
        self.assertEqual(row.endpoint['base_url'], 'http://new:1')

    def test_a_model_used_before_and_after_the_tag_is_listed_once(self):
        team_link.forget()
        provider_models.record_use(self.ws, 'openrouter', 'anthropic/claude-x')
        provider_models.record_use(self.ws, 'openrouter', 'meta-llama/y')
        self.old(WorkspaceModelUse.objects.all(), 'devtools', '0189_workspace_model_use')
        switch_to(7)
        provider_models.record_use(self.ws, 'openrouter', 'anthropic/claude-x')
        self.push(7)
        self.assertEqual(
            sorted(u['id'] for u in provider_models.used(self.ws, 'openrouter')),
            ['anthropic/claude-x', 'meta-llama/y'],
        )
        self.assertEqual(WorkspaceModelUse.objects.count(), 2)

    def test_an_old_credential_row_alone_is_adopted(self):
        team_link.forget()
        old = WorkspaceCredential.of(self.ws, create=True)
        old.endpoint = {'base_url': 'http://old:1/v1'}
        old.save()
        self.old(WorkspaceCredential.objects.all(), 'devtools', '0177_workspace_isolation')
        self.push(7)
        self.assertEqual(WorkspaceCredential.objects.get().cloud_workspace_id, 7)

    def test_rows_made_signed_out_after_their_tag_stay_unadopted(self):
        team_link.forget()
        workspace_keys.write(self.user, self.ws, 'anthropic', 'sk-ant-loose')
        Skill.objects.create(owner=self.user, workspace=self.ws, name='Loose skill')
        WorkspaceCredential.of(self.ws, create=True)
        self.push(8)
        self.assertEqual(
            set(Connection.objects.values_list('cloud_workspace_id', flat=True)), {None}
        )
        self.assertEqual(set(Skill.objects.values_list('cloud_workspace_id', flat=True)), {None})
        self.assertIsNone(WorkspaceCredential.objects.get().cloud_workspace_id)

    def test_templates_and_chat_both_see_the_adopted_key(self):
        """The owner's report: a key saved before its table was tagged made every template ask
        to connect an AI while one was connected."""
        self.ws.harness = builtin_harness('claude')
        self.ws.save(update_fields=['harness'])
        team_link.forget()
        workspace_keys.write(self.user, self.ws, 'anthropic', 'sk-ant-old')
        self.old(Connection.objects.all(), 'agentbuilder', '0025_workspace_isolation')
        self.push(7)
        chat = self.client.get(f'/api/devtools/workspaces/{self.ws.id}/ai-keys/').json()
        self.assertIn('anthropic', [k['provider'] for k in chat['keys']])
        templates = self.client.get(f'/api/agents/templates/?workspace_id={self.ws.id}').json()
        self.assertEqual({t['provider_gap'] for t in templates}, {''})
        self.assertTrue(all('provider' not in t['missing'] for t in templates))

    def test_an_old_github_whose_slot_is_taken_gives_way_to_the_tagged_one(self):
        old = Connection.objects.create(integration='github', name='Old', owner=self.user,
                                        workspace=self.ws, cloud_workspace_id=None)  # fmt: skip
        self.old(Connection.objects.filter(pk=old.pk), 'agentbuilder', '0025_workspace_isolation')
        new = Connection.objects.create(integration='github', name='New', owner=self.user,
                                        workspace=self.ws)  # fmt: skip
        self.push(7)
        self.assertEqual(list(Connection.objects.values_list('pk', 'cloud_workspace_id')),
                         [(new.pk, 7)])  # fmt: skip

    def test_an_expired_tagged_github_never_displaces_a_live_old_one(self):
        from credentials_core import Verdict, stamps

        old = Connection.objects.create(integration='github', name='Old', owner=self.user,
                                        workspace=self.ws, cloud_workspace_id=None)  # fmt: skip
        self.old(Connection.objects.filter(pk=old.pk), 'agentbuilder', '0025_workspace_isolation')
        gone = stamps(Verdict(False, None, 'gone', expired=True), 'now')
        Connection.objects.create(integration='github', name='New', owner=self.user,
                                  workspace=self.ws, public_config=gone)  # fmt: skip
        self.push(7)
        self.assertEqual(list(Connection.objects.filter(integration='github')
                              .values_list('pk', 'cloud_workspace_id')), [(old.pk, 7)])  # fmt: skip

    def test_adoption_leaves_one_anthropic_account_the_live_newest(self):
        old = Connection.objects.create(integration='anthropic', name='Old', owner=self.user,
                                        workspace=self.ws, cloud_workspace_id=None)  # fmt: skip
        self.old(Connection.objects.filter(pk=old.pk), 'agentbuilder', '0025_workspace_isolation')
        new = Connection.objects.create(integration='anthropic', name='New', owner=self.user,
                                        workspace=self.ws)  # fmt: skip
        self.push(7)
        rows = Connection.objects.filter(integration='anthropic', project__isnull=True)
        self.assertEqual(list(rows.values_list('pk', flat=True)), [new.pk])
