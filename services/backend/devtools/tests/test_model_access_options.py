"""Whether a project may run on a Claude subscription, said before anyone presses.

A cloud project never may; one that runs on this computer may. `GET
/projects/{id}/credentials/` carries `subscription_available` and
`subscription_unavailable_reason`; `GET /model-access/options/?execution_mode=` gives the
same two before a project exists. The reason IS the sentence the switch is refused with --
asked of the same function, and compared here against the refusal itself.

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

    def project(self, mode, here=False, **fields):
        project = mkproject(owner=self.user, name=f'P-{mode}', execution_mode=mode, **fields)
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

    def options(self, mode):
        return self.client.get(f'{OPTIONS}?execution_mode={mode}')


@override_settings(MODEL_ACCESS_SUBSCRIPTION_STORE=False)
class WhereNoTokenIsStored(_Base):
    def test_a_cloud_project_is_told_up_front_in_the_sentence_the_switch_would_get(self):
        cloud = self.project('cloud', github_repo='o/r', model_access='api_key')
        status = self.status(cloud)
        refused = self.switch(cloud)
        self.assertEqual(refused.status_code, 409)
        self.assertEqual(
            (status['subscription_available'], status['subscription_unavailable_reason']),
            (False, refused.json()['detail']),
        )
        self.assertEqual(self.options('cloud').json(), {
            'subscription_available': False,
            'subscription_unavailable_reason': refused.json()['detail'],
        })  # fmt: skip

    def test_a_local_project_may_and_the_switch_is_taken(self):
        local = self.project('local', model_access='api_key')
        status = self.status(local)
        self.assertEqual(
            (status['subscription_available'], status['subscription_unavailable_reason']),
            (True, ''),
        )
        self.assertEqual(self.switch(local).status_code, 200)
        self.assertEqual(
            self.options('local').json(),
            {'subscription_available': True, 'subscription_unavailable_reason': ''},
        )


@override_settings(MODEL_ACCESS_SUBSCRIPTION_STORE=True, BOX_RPC_TRANSPORT='inproc')
class WhereOneIs(_Base):
    def test_a_cloud_project_may_not_and_one_that_runs_here_may(self):
        cloud = self.project('cloud', github_repo='o/r', model_access='api_key')
        status = self.status(cloud)
        refused = self.switch(cloud)
        self.assertEqual(refused.status_code, 409)
        self.assertEqual(
            (status['subscription_available'], status['subscription_unavailable_reason']),
            (False, refused.json()['detail']),
        )
        self.assertEqual(self.options('cloud').json(), {
            'subscription_available': False,
            'subscription_unavailable_reason': refused.json()['detail'],
        })  # fmt: skip
        here = self.project('local', here=True, model_access='api_key')
        self.assertTrue(self.status(here)['subscription_available'])
        self.assertTrue(self.options('local').json()['subscription_available'])
        self.assertEqual(self.switch(here).status_code, 200)

    def test_saving_a_token_does_not_switch_the_project_to_it(self):
        local = self.project('local', here=True, model_access='api_key')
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
        for store in (True, False):
            with override_settings(MODEL_ACCESS_SUBSCRIPTION_STORE=store):
                for mode in ('local', 'cloud'):
                    body = self.options(mode).json()
                    self.assertEqual(
                        set(body), {'subscription_available', 'subscription_unavailable_reason'}
                    )
                    self.assertNotIn('MODEL_ACCESS', str(body))

    def test_an_unknown_kind_of_project_is_refused_and_a_stranger_gets_nothing(self):
        self.assertEqual(self.options('desktop').status_code, 400)
        self.assertEqual(self.client.get(OPTIONS).status_code, 422)
        stranger = self.client_class().get(f'{OPTIONS}?execution_mode=cloud')
        self.assertEqual(stranger.status_code, 401)
        self.assertNotIn('subscription', stranger.content.decode())
        self.assertEqual(self.client.post(f'{OPTIONS}?execution_mode=cloud').status_code, 405)
