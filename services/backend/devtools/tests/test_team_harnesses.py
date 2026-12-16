"""A TEAM harness: made by any member of a workspace, held by the workspace (no owner), seen and
changed by every member, and the only harness besides a built-in that may be the team's default.
It lives on the Varic server alone; the pass carries the default's roles to every desktop.

    infra/scripts/backend_tests.sh devtools.tests.test_team_harnesses
"""

from types import SimpleNamespace
from unittest import mock

from django.contrib.auth.models import User
from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings, tag

from .. import team_pass, this_computer, workspace_keys
from ..factories import builtin_harness, workspace_for
from ..harness import autopick
from ..models import DevToolsHarness, WorkspaceMembership

GATEWAY = 'openrouter/meta-llama/llama-4-maverick'
URL = '/api/devtools/harnesses/'


def body(**over):
    return {'name': 'Ours', 'worker_model': GATEWAY, 'review_model': GATEWAY, **over}


@tag('desktop')
@override_settings(BOX_RPC_TRANSPORT='redis', PUBLIC_APP_URL='https://varic.test')
class _Team(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user('owner', 'o@t.com', 'pw')
        self.ws = workspace_for(self.owner)
        self.member = self._join('member')
        self.stranger = User.objects.create_user('stranger', 's@t.com', 'pw')
        self.other = workspace_for(self.stranger)
        self.client.force_login(self.member)

    def _join(self, name):
        user = User.objects.create_user(name, f'{name}@t.com', 'pw')
        WorkspaceMembership.objects.create(
            workspace=self.ws,
            user=user,
            role=WorkspaceMembership.Role.MEMBER,
            status=WorkspaceMembership.Status.ACTIVE,
        )
        return user

    def create(self, ws=None, **over):
        return self.client.post(
            URL, body(workspace_id=(ws or self.ws).id, **over), content_type='application/json'
        )

    def listed(self, ws=None):
        rows = self.client.get(f'{URL}?workspace_id={(ws or self.ws).id}').json()['harnesses']
        return {h['id']: h for h in rows}

    def default(self, harness_id, user=None):
        self.client.force_login(user or self.member)
        return self.client.patch(
            f'/api/devtools/workspaces/{self.ws.id}/',
            {'harness_id': harness_id},
            content_type='application/json',
        )


class TeamHarnessCrud(_Team):
    def test_a_member_makes_one_the_workspace_holds_and_every_member_sees(self):
        r = self.create()
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(r.json()['team'])
        row = DevToolsHarness.objects.get(pk=r.json()['id'])
        self.assertEqual(
            (row.workspace_id, row.owner_id, row.is_builtin), (self.ws.id, None, False)
        )
        self.client.force_login(self.owner)
        self.assertTrue(self.listed()[row.id]['team'])
        self.assertNotIn(row.id, {h['id'] for h in self.client.get(URL).json()['harnesses']})

    def test_any_member_edits_and_deletes_it(self):
        made = self.create().json()['id']
        self.client.force_login(self.owner)
        r = self.client.put(f'{URL}{made}/', {'name': 'Renamed'}, content_type='application/json')
        self.assertEqual(
            (r.status_code, r.json()['name'], r.json()['team']), (200, 'Renamed', True)
        )
        self.client.force_login(self._join('third'))
        self.assertEqual(self.client.delete(f'{URL}{made}/').status_code, 200)
        self.assertFalse(DevToolsHarness.objects.filter(pk=made).exists())

    def test_a_member_leaving_never_takes_it_with_them(self):
        made = self.create().json()['id']
        self.member.delete()
        self.assertTrue(DevToolsHarness.objects.filter(pk=made).exists())

    def test_someone_outside_the_workspace_neither_sees_nor_changes_it(self):
        made = self.create().json()['id']
        self.client.force_login(self.stranger)
        self.assertNotIn(made, self.listed())
        self.assertNotIn(made, self.listed(self.other))
        self.assertEqual(self.create().status_code, 404)
        r = self.client.put(f'{URL}{made}/', {'name': 'Mine now'}, content_type='application/json')
        self.assertEqual(r.status_code, 404)
        self.assertEqual(self.client.delete(f'{URL}{made}/').status_code, 404)
        self.assertEqual(DevToolsHarness.objects.get(pk=made).name, 'Ours')

    def test_a_change_naming_a_workspace_lands_there_or_nowhere(self):
        made = self.create().json()['id']
        WorkspaceMembership.objects.create(workspace=self.other, user=self.member,
            role=WorkspaceMembership.Role.MEMBER, status=WorkspaceMembership.Status.ACTIVE)  # fmt: skip
        elsewhere = f'{URL}{made}/?workspace_id={self.other.id}'
        r = self.client.put(elsewhere, {'name': 'X'}, content_type='application/json')
        self.assertEqual(r.status_code, 404)
        self.assertEqual(self.client.delete(elsewhere).status_code, 404)
        here = f'{URL}{made}/?workspace_id={self.ws.id}'
        self.assertEqual(self.client.delete(here).status_code, 200)

    def test_its_models_are_checked_like_any_harness(self):
        self.assertEqual(self.create(worker_model='nope').status_code, 400)

    def test_the_desktop_profile_holds_no_team_harness(self):
        with override_settings(BOX_RPC_TRANSPORT='inproc'):
            self.assertEqual(self.create().status_code, 404)
        self.assertFalse(DevToolsHarness.objects.filter(workspace__isnull=False).exists())

    def test_a_harness_is_one_persons_or_one_workspaces_never_both(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            DevToolsHarness.objects.create(id='b' * 32, name='Both', owner=self.owner,
                workspace=self.ws, worker_model='w', review_model='r')  # fmt: skip


class TeamDefault(_Team):
    def test_a_member_sets_a_team_harness_as_the_default(self):
        made = self.create().json()['id']
        r = self.default(made)
        self.assertEqual((r.status_code, r.json()['harness_id']), (200, made))
        self.assertEqual(self.default('codex').json()['harness_id'], builtin_harness('codex').id)

    def test_a_private_harness_is_refused_for_everyone_admins_too(self):
        for user in (self.member, self.owner):
            mine = DevToolsHarness.objects.create(id=uuid_of(user), name='Mine', owner=user,
                worker_model=GATEWAY, review_model=GATEWAY)  # fmt: skip
            r = self.default(mine.id, user)
            self.assertEqual(r.status_code, 400, user.username)
            self.assertIn('team harness', r.json()['detail'])
        self.ws.refresh_from_db()
        self.assertIsNone(self.ws.harness_id)

    def test_another_workspaces_team_harness_is_refused(self):
        theirs = DevToolsHarness.objects.create(id='t' * 32, name='Theirs', workspace=self.other,
            worker_model=GATEWAY, review_model=GATEWAY)  # fmt: skip
        self.assertEqual(self.default(theirs.id).status_code, 400)

    def test_the_default_is_not_deleted_until_another_is_chosen(self):
        made = self.create().json()['id']
        self.default(made)
        r = self.client.delete(f'{URL}{made}/')
        self.assertEqual(r.status_code, 409)
        self.assertEqual(r.json()['detail'], 'It is the team’s default — choose another first.')
        self.default('')
        self.assertEqual(self.client.delete(f'{URL}{made}/').status_code, 200)

    def test_a_stored_default_that_was_an_admins_own_becomes_the_teams(self):
        from importlib import import_module

        from django.apps import apps

        mine = DevToolsHarness.objects.create(id='a' * 32, name='Admins', owner=self.owner,
            worker_model=GATEWAY, review_model=GATEWAY, agent_models={'bughunter': GATEWAY})  # fmt: skip
        type(self.ws).objects.filter(pk=self.ws.pk).update(harness=mine)
        import_module(
            'devtools.migrations.0200_harness_defaults_to_team'
        ).defaults_become_team_harnesses(apps, None)
        self.ws.refresh_from_db()
        ours = self.ws.harness
        self.assertEqual(
            (ours.workspace_id, ours.owner_id, ours.name), (self.ws.id, None, 'Admins')
        )
        self.assertEqual(ours.agent_models, {'bughunter': GATEWAY})
        self.assertTrue(DevToolsHarness.objects.filter(pk=mine.pk, owner=self.owner).exists())


class ThePass(_Team):
    def setUp(self):
        super().setUp()
        with mock.patch.object(workspace_keys.agent_models, 'fetch', return_value=[]):
            workspace_keys.save(self.owner, self.ws, 'openai', 'sk-team')

    def rev(self):
        rows = self.client.get('/api/devtools/workspaces/').json()
        return next(w['harness_rev'] for w in rows if w['id'] == self.ws.id)

    def test_it_carries_the_team_harness_and_its_revision_moves_on_an_edit(self):
        self.assertEqual(self.rev(), '')
        made = self.create(agent_models={'bughunter': GATEWAY}).json()['id']
        self.default(made)
        minted = self.client.post(f'/api/devtools/workspaces/{self.ws.id}/team-pass/').json()
        self.assertEqual(minted['harness']['worker_model'], GATEWAY)
        self.assertEqual(minted['harness']['agent_models'], {'bughunter': GATEWAY})
        first = self.rev()
        self.assertTrue(first)
        self.assertEqual(minted['harness_rev'], first)
        self.client.put(f'{URL}{made}/', {'review_model': 'openrouter/qwen/qwen3-coder'},
                        content_type='application/json')  # fmt: skip
        self.assertNotEqual(self.rev(), first, 'same id, other models: the desktop mints again')
        self.assertEqual(self.rev(), team_pass.harness_rev(DevToolsHarness.objects.get(pk=made)))


class FirstConnect(_Team):
    SERVER = {'models': ['q'], 'checks': {'v': 2, 'models': {'q': {'verdict': 'ready'}}}}

    def test_a_members_server_makes_a_team_harness_on_it(self):
        request = SimpleNamespace(user=self.member)
        with mock.patch.object(this_computer, 'desktop', return_value=False):
            autopick.after_connect(request, 'endpoint', workspace=self.ws,
                                   endpoint=self.SERVER, tested='q')  # fmt: skip
        self.ws.refresh_from_db()
        chosen = self.ws.harness
        self.assertEqual((chosen.workspace_id, chosen.owner_id), (self.ws.id, None))
        self.assertEqual((chosen.worker_model, chosen.review_model), ('endpoint/q', 'endpoint/q'))
        self.assertEqual(request.harness_set, 'q')

    def test_one_already_on_that_model_is_found_not_made_twice(self):
        request = SimpleNamespace(user=self.member)
        with mock.patch.object(this_computer, 'desktop', return_value=False):
            autopick.after_connect(request, 'endpoint', workspace=self.ws,
                                   endpoint=self.SERVER, tested='q')  # fmt: skip
            self.ws.harness = None
            self.ws.save(update_fields=['harness'])
            autopick.after_connect(SimpleNamespace(user=self.owner), 'endpoint',
                                   workspace=self.ws, endpoint=self.SERVER, tested='q')  # fmt: skip
        self.assertEqual(DevToolsHarness.objects.filter(workspace=self.ws).count(), 1)


def uuid_of(user):
    return f'{user.id:032x}'
