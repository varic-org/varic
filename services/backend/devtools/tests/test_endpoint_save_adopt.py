"""Saving a server stands on a finished Test server run, and a failed required check blocks it
(R553).

    infra/scripts/backend_tests.sh devtools.tests.test_endpoint_save_adopt
"""

import json
from datetime import timedelta
from unittest import mock

from cryptography.fernet import Fernet
from django.contrib.auth.models import User
from django.test import TestCase, override_settings

from credentials_core import ENDPOINT_SERVER_CLOUD, ENDPOINT_SERVER_LOCAL, private_reach
from credentials_core.checks.fake_servers_harness import FakeServer

from .. import endpoint_checks
from ..endpoint_checks_harness import finished_run, public_dns
from ..factories import mkproject
from ..models import EndpointCheckRun, ProjectCredential

_PRIMARY_KEY = Fernet.generate_key().decode()
SERVER = 'https://gpu-01.acme.example'
KEY = 'sk-my-own-server'
_NO_LIST = private_reach.refusal(private_reach.NO_LIST, '10.0.0.5')


@override_settings(CREDENTIAL_ENCRYPTION_KEY=_PRIMARY_KEY)
class SavingAServer(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('sv_a', 'a@test.com', 'pw')
        self.other = User.objects.create_user('sv_b', 'b@test.com', 'pw')
        self.project = mkproject(name='A', github_repo='a/a', owner=self.user)
        self.client.force_login(self.user)
        dns = mock.patch('socket.getaddrinfo', side_effect=public_dns)
        dns.start()
        self.addCleanup(dns.stop)

    def _put(self, **body):
        return self.client.put(
            f'/api/devtools/projects/{self.project.id}/endpoint/',
            data=json.dumps({'base_url': SERVER, 'token': KEY, **body}),
            content_type='application/json',
        )

    def _run(self, **kw):
        return finished_run(kw.pop('user', self.user), kw.pop('project', self.project),
                            base_url=kw.pop('base_url', SERVER), token=kw.pop('token', KEY), **kw)  # fmt: skip

    def _stored(self):
        cred = ProjectCredential.objects.filter(project=self.project).first()
        return cred.endpoint if cred else {}

    def test_a_ready_run_is_adopted_by_id_and_its_summary_stored(self):
        run = self._run()
        resp = self._put(check_run_id=str(run.pk))
        self.assertEqual(resp.status_code, 200, resp.content)
        stored = self._stored()
        self.assertEqual(stored['models'], ['qwen3:8b'])
        self.assertEqual(stored['tool_support'], 'tools')
        mine = stored['checks']['models']['qwen3:8b']
        self.assertEqual(mine['tested_model'], 'qwen3:8b')
        self.assertEqual(mine['statuses']['tool_call']['status'], 'passed')
        self.assertNotIn('"requests"', json.dumps(stored['checks']))
        self.assertEqual(resp.json()['checks']['models']['qwen3:8b']['verdict'], 'ready')

    def test_without_an_id_the_matching_run_is_found_by_fingerprint(self):
        self._run()
        self.assertEqual(self._put().status_code, 200)

    def test_no_run_means_test_first(self):
        resp = self._put()
        self.assertEqual(resp.status_code, 409)
        self.assertEqual(resp.json()['detail'], endpoint_checks.TEST_FIRST)
        self.assertEqual(self._stored(), {})

    def test_a_run_that_does_not_match_what_is_saved_is_not_adopted(self):
        for label, kw in (
            ('another user', {'user': self.other}),
            ('another key', {'token': 'sk-different'}),
            ('another address', {'base_url': 'https://other.acme.example'}),
            ('another model', {'model': 'llama3'}),
            ('the local guard', {'kind': ENDPOINT_SERVER_LOCAL}),
            ('still running', {'state': EndpointCheckRun.State.RUNNING}),
            ('stopped', {'state': EndpointCheckRun.State.CANCELLED}),
        ):
            with self.subTest(label):
                EndpointCheckRun.objects.all().delete()
                run = self._run(**kw)
                self.assertEqual(self._put().status_code, 409)
                self.assertEqual(self._put(check_run_id=str(run.pk)).status_code, 409)

    def test_a_run_finished_hours_ago_still_stands_while_it_is_kept(self):
        # No adoption window: the fingerprint proves it is the same server, so the run stands
        # until `reap` deletes it (a wizard run expired between Test and Create, 2026-11-05).
        run = self._run(age=endpoint_checks.KEEP_FOR - timedelta(hours=1))
        self.assertEqual(self._put(check_run_id=str(run.pk)).status_code, 200)
        self.assertEqual(self._put().status_code, 200)

    def test_a_run_from_another_project_is_not_adopted(self):
        elsewhere = mkproject(name='C', github_repo='c/c', owner=self.user)
        self._run(project=elsewhere)
        self.assertEqual(self._put().status_code, 409)

    def test_a_wizard_run_is_adopted_by_the_project_it_created(self):
        self._run(project=None, kind=endpoint_checks.kind_for(self.project))
        self.assertEqual(self._put().status_code, 200)

    def test_a_wizard_run_under_the_local_guard_saves_a_public_server_to_a_cloud_kind_project(
        self,
    ):
        # Review #942 (3): the desktop wizard tests under the local guard; a local project
        # made without a folder resolves to the cloud kind, and was refused TEST_FIRST forever.
        self.assertEqual(endpoint_checks.kind_for(self.project), ENDPOINT_SERVER_CLOUD)
        run = self._run(project=None, kind=ENDPOINT_SERVER_LOCAL)
        self.assertEqual(self._put(check_run_id=str(run.pk)).status_code, 200)

    def test_a_private_address_the_wizard_tested_locally_is_never_adopted_by_a_cloud_project(
        self,
    ):
        self._run(project=None, kind=ENDPOINT_SERVER_LOCAL, base_url='https://10.0.0.5')
        resp = self._put(base_url='https://10.0.0.5')
        self.assertEqual(resp.status_code, 422)
        self.assertEqual(resp.json()['detail'], _NO_LIST)
        self.assertEqual(self._stored(), {})

    def test_a_failed_required_check_blocks_and_names_the_checks(self):
        # A real run (F12): a 4k window and tool calls written as prose.
        run = self._run(fake=FakeServer(window=4096, tools='prose'))
        resp = self._put()
        self.assertEqual(resp.status_code, 422)
        titles = {r['id']: r['title'] for r in run.report['rows']}
        self.assertEqual(
            resp.json()['detail'],
            f"Can't save yet: qwen3:8b failed {len(run.report['blocking'])} checks Varic "
            f'needs — {", ".join(titles[i] for i in run.report["blocking"])}. Pick another '
            "model or change your server's settings, then test again.",
        )
        self.assertIn('window', run.report['blocking'])
        self.assertIn('tool_call', run.report['blocking'])
        self.assertEqual(self._stored(), {})

    def test_a_required_check_the_clock_never_reached_blocks_with_test_again(self):
        self._run(clock_out_at='no_tool_needed')
        resp = self._put()
        self.assertEqual(resp.status_code, 422)
        self.assertEqual(
            resp.json()['detail'],
            "Can't save yet: the test ran out of time before Runs agents. Test again — the "
            'model is loaded now, so the second run is usually faster.',
        )

    def test_a_refused_connection_keeps_its_own_sentence(self):
        self._run(token='sk-not-the-key-it-was-started-with', fake=FakeServer(key='sk-right'))
        resp = self._put(token='sk-not-the-key-it-was-started-with')
        self.assertEqual(resp.status_code, 422)
        self.assertEqual(
            resp.json()['detail'],
            'Your server rejected that key (HTTP 401). Check the key it was started with and '
            'paste it again.',
        )

    def test_a_malformed_run_id_is_test_first_not_a_500(self):
        self._run()
        self.assertEqual(self._put(check_run_id='not-a-uuid').status_code, 409)

    def test_the_guard_is_rerun_even_with_a_valid_run(self):
        self._run(base_url='https://10.0.0.5')
        resp = self._put(base_url='https://10.0.0.5')
        self.assertEqual(resp.status_code, 422)
        self.assertEqual(resp.json()['detail'], _NO_LIST)
