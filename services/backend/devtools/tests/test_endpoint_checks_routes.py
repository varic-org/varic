"""Test server's routes: start, read as it fills, stream, stop — and only for the person who
started it (R552, R554).

Hermetic: the model server is a `FakeServer` behind httpx's MockTransport, and on this
(cloud) kind the address's DNS answer is patched to a public IP, so nothing is dialled.

    infra/scripts/backend_tests.sh devtools.tests.test_endpoint_checks_routes
"""

import json
import socket
import uuid
from contextlib import nullcontext
from datetime import timedelta
from unittest import mock

from cryptography.fernet import Fernet
from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.utils import timezone

from credentials_core import ENDPOINT_SERVER_CLOUD
from credentials_core.checks.fake_servers_harness import KEY, FakeServer, serving

from .. import endpoint_checks
from ..factories import mkproject
from ..models import EndpointCheckRun, Project

_PRIMARY_KEY = Fernet.generate_key().decode()
SERVER = 'https://gpu-01.acme.example/v1'
_PUBLIC = [(socket.AF_INET, socket.SOCK_STREAM, 6, '', ('93.184.216.34', 443))]


@override_settings(CREDENTIAL_ENCRYPTION_KEY=_PRIMARY_KEY)
class CheckRunRoutes(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('ck_a', 'a@test.com', 'pw')
        self.other = User.objects.create_user('ck_b', 'b@test.com', 'pw')
        self.project = mkproject(name='A', github_repo='a/a', owner=self.user)
        self.client.force_login(self.user)

    def _start(self, url=None, **body):
        with mock.patch('core.background.submit') as submit:
            resp = self.client.post(
                url or f'/api/devtools/projects/{self.project.id}/endpoint/checks/',
                data=json.dumps({'base_url': SERVER, 'token': KEY, **body}),
                content_type='application/json',
            )
        self.assertEqual(resp.status_code, 200, resp.content)
        self.submitted = submit.call_args
        return resp.json()['run_id']

    def _execute(self, run_id, resolve=True):
        dns = mock.patch('socket.getaddrinfo', return_value=_PUBLIC) if resolve else nullcontext()
        with dns, serving(FakeServer(key=KEY)):
            endpoint_checks.execute(run_id)

    def test_start_hands_the_task_the_run_id_and_never_the_key(self):
        run_id = self._start()
        self.assertEqual(self.submitted.args[1:], (run_id,))
        run = EndpointCheckRun.objects.get(pk=run_id)
        self.assertEqual(run.state, 'queued')
        self.assertNotIn(KEY.encode(), bytes(run.secret_enc))
        self.assertEqual(run.kind, ENDPOINT_SERVER_CLOUD)

    def test_the_kind_is_this_planes_and_never_the_projects(self):
        """THE GUARD FOLLOWS THE PROBER. `execution_mode` is client-set, so a kind derived from
        it let any signed-in user aim this process at loopback or the metadata endpoint — an
        authenticated SSRF found in review. A local-mode project still gets the cloud guard."""
        Project.objects.filter(id=self.project.id).update(
            execution_mode=Project.ExecutionMode.LOCAL
        )
        for url in ('https://localhost:11434', 'https://169.254.169.254/latest/meta-data/'):
            with self.subTest(url):
                run_id = self._start(base_url=url)
                self.assertEqual(
                    EndpointCheckRun.objects.get(pk=run_id).kind, ENDPOINT_SERVER_CLOUD
                )
                self._execute(run_id, resolve=False)
                run = EndpointCheckRun.objects.get(pk=run_id)
                self.assertEqual(run.report['blocking'], ['reachable'])

    def test_a_run_fills_and_reads_back_with_its_verdict(self):
        run_id = self._start()
        self._execute(run_id)
        page = self.client.get(f'/api/devtools/endpoint/checks/{run_id}/').json()
        self.assertEqual(page['state'], 'done')
        self.assertEqual(page['verdict'], 'ready', page)
        self.assertEqual(len(page['rows']), 24)
        self.assertEqual(page['tested_model'], 'qwen3:8b')
        self.assertEqual([r['seq'] for r in page['rows']], list(range(1, 25)))
        later = self.client.get(f'/api/devtools/endpoint/checks/{run_id}/?after=21').json()
        self.assertEqual([r['id'] for r in later['rows']], ['images', 'multi_turn', 'instructions'])
        self.assertNotIn(KEY, json.dumps(page))

    def test_the_wizard_starts_a_run_with_no_project(self):
        run_id = self._start(url='/api/devtools/endpoint/checks/')
        self.assertIsNone(EndpointCheckRun.objects.get(pk=run_id).project)

    def test_only_the_starter_can_read_stream_or_stop_it(self):
        run_id = self._start()
        self.client.force_login(self.other)
        for method, path in (
            ('get', f'/api/devtools/endpoint/checks/{run_id}/'),
            ('post', f'/api/devtools/endpoint/checks/{run_id}/cancel/'),
        ):
            with self.subTest(path=path):
                self.assertEqual(getattr(self.client, method)(path).status_code, 404)
        self.assertEqual(
            self.client.get(f'/api/devtools/endpoint/checks/{uuid.uuid4()}/').status_code, 404
        )

    def test_another_users_project_cannot_start_one(self):
        foreign = mkproject(name='B', github_repo='b/b', owner=self.other)
        resp = self.client.post(
            f'/api/devtools/projects/{foreign.id}/endpoint/checks/',
            data=json.dumps({'base_url': SERVER}),
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 404)

    def test_stop_marks_the_run_and_the_task_skips_the_rest(self):
        run_id = self._start()
        # A Stop that lands as the worker claims the run: the flag, still queued.
        EndpointCheckRun.objects.filter(pk=run_id).update(cancel_requested=True)
        self._execute(run_id)
        run = EndpointCheckRun.objects.get(pk=run_id)
        self.assertEqual(run.state, 'cancelled')
        self.assertEqual({r['reason'] for r in run.results.values()}, {'Stopped'})
        self.assertIsNone(run.secret_enc)

    def test_a_second_press_answers_with_the_run_already_going(self):
        first = self._start()
        self.assertEqual(self._start(), first)
        self.assertFalse(EndpointCheckRun.objects.get(pk=first).cancel_requested)

    def test_another_projects_or_the_wizards_run_is_left_alone(self):
        other = mkproject(name='A2', github_repo='a/a2', owner=self.user)
        mine = self._start()
        wizard = self._start(
            url='/api/devtools/endpoint/checks/', base_url='https://gpu-02.acme.example'
        )
        self.assertNotEqual(mine, wizard)
        self.assertFalse(EndpointCheckRun.objects.filter(cancel_requested=True).exists())
        # Two at once per person (G2): a third waits for one of them.
        resp = self.client.post(
            f'/api/devtools/projects/{other.id}/endpoint/checks/',
            data=json.dumps({'base_url': 'https://gpu-03.acme.example', 'token': KEY}),
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 409)
        self.assertIn('Two tests are already running', resp.json()['detail'])

    def test_one_test_at_a_time_on_one_server(self):
        # H3: two runs on one GPU skew each other — another model on the same server waits.
        self._start(model='a')
        resp = self.client.post(
            f'/api/devtools/projects/{self.project.id}/endpoint/checks/',
            data=json.dumps({'base_url': SERVER, 'token': KEY, 'model': 'b'}),
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 409)
        self.assertEqual(resp.json()['detail'], endpoint_checks.SAME_SERVER)

    def test_someone_elses_test_on_a_shared_server_does_not_block_mine(self):
        # Review #942: hosted, two people test one public endpoint — neither waits on, or
        # learns of, the other's run.
        self._start(model='a')
        self.client.force_login(self.other)
        self._start(url='/api/devtools/endpoint/checks/', model='b')
        self.client.force_login(self.user)
        resp = self.client.post(
            '/api/devtools/endpoint/checks/',
            data=json.dumps({'base_url': SERVER, 'token': KEY, 'model': 'c'}),
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 409)
        self.assertEqual(resp.json()['detail'], endpoint_checks.SAME_SERVER)

    def test_a_key_is_cleaned_and_one_that_cannot_be_sent_is_refused_by_name(self):
        run_id = self._start(token=f'  {KEY}\n')
        from .. import crypto

        sent = json.loads(crypto.decrypt(EndpointCheckRun.objects.get(pk=run_id).secret_enc))
        self.assertEqual(sent['token'], KEY)
        resp = self.client.post(
            f'/api/devtools/projects/{self.project.id}/endpoint/checks/',
            data=json.dumps({'base_url': SERVER, 'token': '\u200bsk-key'}),
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 422)
        self.assertEqual(resp.json()['detail'], endpoint_checks.BAD_KEY)

    def test_stop_on_a_queued_run_ends_it_at_once_and_wipes_the_key(self):
        run_id = self._start()
        page = self.client.post(f'/api/devtools/endpoint/checks/{run_id}/cancel/').json()
        self.assertEqual(page['state'], 'cancelled')
        self.assertIsNone(EndpointCheckRun.objects.get(pk=run_id).secret_enc)

    def test_a_run_nothing_picked_up_says_how_long_it_has_waited(self):
        run_id = self._start()
        EndpointCheckRun.objects.filter(pk=run_id).update(
            created_at=timezone.now() - timedelta(seconds=90)
        )
        page = self.client.get(f'/api/devtools/endpoint/checks/{run_id}/').json()
        self.assertGreaterEqual(page['queued_s'], 90)

    def test_the_hosted_sweep_fails_a_dead_run_and_wipes_every_idle_key(self):
        dead, done = self._start(), self._start(base_url='https://other.acme.example')
        EndpointCheckRun.objects.filter(pk=dead).update(
            state='running', updated_at=timezone.now() - timedelta(minutes=25)
        )
        EndpointCheckRun.objects.filter(pk=done).update(state='done')
        from ..tasks import reap_endpoint_checks

        reap_endpoint_checks()
        for pk, state in ((dead, 'failed'), (done, 'done')):
            run = EndpointCheckRun.objects.get(pk=pk)
            self.assertEqual((run.state, run.secret_enc), (state, None))

    def test_a_run_that_stopped_writing_long_ago_reads_as_interrupted(self):
        run_id = self._start()
        EndpointCheckRun.objects.filter(pk=run_id).update(
            state='running', updated_at=timezone.now() - timedelta(minutes=22)
        )
        page = self.client.get(f'/api/devtools/endpoint/checks/{run_id}/').json()
        self.assertEqual(page['state'], 'failed')
        self.assertEqual(page['error'], endpoint_checks.INTERRUPTED)
        self.assertIsNone(EndpointCheckRun.objects.get(pk=run_id).secret_enc)

    def test_runs_older_than_a_day_are_pruned_on_the_next_start(self):
        old = self._start()
        EndpointCheckRun.objects.filter(pk=old).update(
            created_at=timezone.now() - timedelta(hours=25), state='done'
        )
        self._start()
        self.assertFalse(EndpointCheckRun.objects.filter(pk=old).exists())

    def test_the_catalog_lists_the_checks_before_any_run(self):
        rows = self.client.get('/api/devtools/endpoint/checks/catalog/').json()['checks']
        self.assertEqual(len(rows), 24)
        self.assertEqual(rows[0]['title'], 'Server reachable')

    def test_a_private_address_is_refused_by_the_cloud_guard(self):
        run_id = self._start(base_url='https://10.0.0.5')
        self._execute(run_id, resolve=False)
        run = EndpointCheckRun.objects.get(pk=run_id)
        self.assertEqual(run.report['blocking'], ['reachable'])
