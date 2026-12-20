"""Whether a project may run on a Claude subscription, said before anyone presses.

A team project never may; a personal one that runs on this computer may. `GET
/projects/{id}/credentials/` carries `subscription_available` and
`subscription_unavailable_reason`; `GET /model-access/options/` gives the same two before a
project exists. The reason IS the sentence the switch is refused with -- asked of the same
function, and compared here against the refusal itself.

Saving a credential for an option does not switch to it: the screen PATCHes.

    infra/scripts/backend_tests.sh devtools.tests.test_model_access_options
"""

from django.contrib.auth.models import User
from django.test import TestCase, override_settings, tag

from ..factories import attach_box, mkproject
from ..models import Project

OPTIONS = '/api/devtools/model-access/options/'


@tag('desktop')
class _Base(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('me', 'me@example.com', 'pw')
        self.client.force_login(self.user)

    def project(self, name, here=False, **fields):
        project = mkproject(owner=self.user, name=name, **fields)
        if here:
            attach_box(project, this_computer=True)
        return project

    def status(self, project):
        res = self.client.get(f'/api/devtools/projects/{project.id}/credentials/')
        self.assertEqual(res.status_code, 200, res.content)
        return res.json()

    def switch(self, project):
        return self.client.patch(
            f'/api/devtools/projects/{project.id}/',
            {'model_access': 'subscription'},
            content_type='application/json',
        )

    def options(self):
        return self.client.get(OPTIONS)


@override_settings(MODEL_ACCESS_SUBSCRIPTION_STORE=True, BOX_RPC_TRANSPORT='redis')
class InATeamWorkspace(_Base):
    def test_a_team_project_is_told_up_front_in_the_sentence_the_switch_would_get(self):
        team = self.project('T', github_repo='o/r', model_access='api_key')
        status = self.status(team)
        refused = self.switch(team)
        self.assertEqual(refused.status_code, 409)
        self.assertEqual(
            (status['subscription_available'], status['subscription_unavailable_reason']),
            (False, refused.json()['detail']),
        )
        self.assertEqual(self.options().json(), {
            'subscription_available': False,
            'subscription_unavailable_reason': refused.json()['detail'],
        })  # fmt: skip


@override_settings(MODEL_ACCESS_SUBSCRIPTION_STORE=True, BOX_RPC_TRANSPORT='inproc')
class InAPersonalWorkspace(_Base):
    def test_one_that_runs_here_may(self):
        here = self.project('H', here=True, model_access='api_key')
        self.assertTrue(self.status(here)['subscription_available'])
        self.assertTrue(self.options().json()['subscription_available'])
        self.assertEqual(self.switch(here).status_code, 200)

    def test_saving_a_token_does_not_switch_the_project_to_it(self):
        local = self.project('H', here=True, model_access='api_key')
        res = self.client.put(
            f'/api/devtools/projects/{local.id}/credentials/',
            {'claude_oauth_token': 'sk-ant-oat01-FAKE-options'},
            content_type='application/json',
        )
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual((res.json()['subscription_set'], res.json()['model_access']),
                         (True, 'api_key'))  # fmt: skip
        self.assertEqual(Project.objects.get(pk=local.pk).model_access, 'api_key')
        self.assertNotIn('sk-ant-oat01', res.content.decode())


class TheOptionsRoute(_Base):
    def test_it_says_those_two_things_and_nothing_else_about_the_server(self):
        for transport in ('inproc', 'redis'):
            with override_settings(BOX_RPC_TRANSPORT=transport):
                body = self.options().json()
                self.assertEqual(
                    set(body), {'subscription_available', 'subscription_unavailable_reason'}
                )
                self.assertNotIn('MODEL_ACCESS', str(body))

    def test_a_stranger_gets_nothing(self):
        stranger = self.client_class().get(OPTIONS)
        self.assertEqual(stranger.status_code, 401)
        self.assertNotIn('subscription', stranger.content.decode())
        self.assertEqual(self.client.post(OPTIONS).status_code, 405)
