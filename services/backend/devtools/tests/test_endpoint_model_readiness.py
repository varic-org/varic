"""Only a model that passed Test server can be picked or run on a project's own server (D2).

A connection with no test record has every model untested (E1).

    infra/scripts/backend_tests.sh devtools.tests.test_endpoint_model_readiness
"""

import json
from unittest import mock

from cryptography.fernet import Fernet
from django.contrib.auth.models import User
from django.test import TestCase, override_settings

from credentials_core.checks import readiness
from credentials_core.checks.fake_servers_harness import FakeServer

from .. import agents_login, endpoint_checks, execution, vendor_route
from ..endpoint_checks_harness import finished_run, public_dns
from ..factories import mkproject
from ..models import ProjectCredential

_PRIMARY_KEY = Fernet.generate_key().decode()
SERVER = 'https://gpu-01.acme.example'
KEY = 'sk-my-own-server'
LISTED = ('qwen3:8b', 'llama3:8b')


@override_settings(CREDENTIAL_ENCRYPTION_KEY=_PRIMARY_KEY)
class OnlyTestedModelsRun(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('rd_a', 'a@test.com', 'pw')
        self.project = mkproject(name='A', github_repo='a/a', owner=self.user)
        self.client.force_login(self.user)
        dns = mock.patch('socket.getaddrinfo', side_effect=public_dns)
        dns.start()
        self.addCleanup(dns.stop)

    def _save(self, model, token=KEY):
        finished_run(
            self.user, self.project, base_url=SERVER, token=token, model=model,
            fake=FakeServer(models=LISTED),
        )  # fmt: skip
        resp = self.client.put(
            f'/api/devtools/projects/{self.project.id}/endpoint/',
            data=json.dumps({'base_url': SERVER, 'token': token, 'model': model}),
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        self.project.refresh_from_db()

    def _stored(self):
        return ProjectCredential.objects.get(project=self.project).endpoint

    def _rows(self):
        body = self.client.get(f'/api/devtools/harnesses/?project_id={self.project.id}').json()
        return {m['id']: m['capabilities'] for m in body['models'] if m['runtime'] == 'endpoint'}

    def test_a_listed_model_that_was_not_tested_is_shown_but_not_pickable(self):
        self._save('qwen3:8b')
        rows = self._rows()
        self.assertNotIn('untested', rows['endpoint/qwen3:8b'])
        self.assertIn('untested', rows['endpoint/llama3:8b'])

    def test_every_surface_refuses_an_untested_model_by_name(self):
        self._save('qwen3:8b')
        self.assertEqual(vendor_route.untested(self.project, 'endpoint/qwen3:8b'), '')
        refused = vendor_route.untested(self.project, 'endpoint/llama3:8b')
        self.assertEqual(refused, readiness.UNTESTED.format(model='llama3:8b'))
        self.assertEqual(
            agents_login.untested(execution.of_project(self.project), 'endpoint', 'llama3:8b'),
            refused,
        )
        self.assertEqual(
            agents_login.untested(execution.of_project(self.project), 'endpoint', 'qwen3:8b'), ''
        )
        # Not the project's server: nothing to say.
        self.assertEqual(vendor_route.untested(self.project, 'claude-haiku-4-5'), '')

    def test_an_agent_on_the_default_server_runs_only_a_tested_model(self):
        from .. import agents, agents_inbox

        self.project.harness = None
        self.project.save(update_fields=['harness'])
        self._save('qwen3:8b')
        data = {'name': 'Blank', 'provider': '', 'model': 'llama3:8b'}
        with self.assertRaisesRegex(ValueError, "hasn't passed Test server"):
            agents.create(self.user, self.project.workspace, data, project=self.project)
        agent = agents.create(
            self.user, self.project.workspace, {**data, 'model': 'qwen3:8b'}, project=self.project
        )
        with self.assertRaisesRegex(ValueError, "hasn't passed Test server"):
            agents_inbox.post(agents_inbox.Source.APP, agent=agent, text='hi',
                              settings={'model': 'llama3:8b'})  # fmt: skip

    def test_the_agents_list_marks_untested_models(self):
        self._save('qwen3:8b')
        listed = [{'id': m, 'name': m} for m in LISTED]
        with mock.patch.object(agents_login.agent_models, 'fetch', return_value=listed):
            out = agents_login.list_models(
                execution.of_project(self.project), 'endpoint', refresh=True
            )
        marks = {m['id']: m.get('capabilities') for m in out['models']}
        self.assertEqual(marks, {'qwen3:8b': None, 'llama3:8b': ['untested']})
        # The servers' saved listings, said as such: never a live fetch it did not make.
        self.assertEqual(out['source'], 'stored')
        # One read of the servers, however many models they list (never one per model).
        few = self._queries_for_list()
        cred = ProjectCredential.objects.get(project=self.project)
        cred.endpoint = {**cred.endpoint, 'models': [*LISTED, *(f'm{i}' for i in range(40))]}
        cred.save()
        self.assertEqual(self._queries_for_list(), few)

    def _queries_for_list(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        with CaptureQueriesContext(connection) as seen:
            agents_login.list_models(execution.of_project(self.project), 'endpoint')
        return len(seen.captured_queries)

    def test_a_second_test_adds_its_model_and_keeps_the_first(self):
        self._save('qwen3:8b')
        self._save('llama3:8b')
        self.assertEqual(set(self._stored()['checks']['models']), set(LISTED))
        self.assertNotIn('untested', self._rows()['endpoint/llama3:8b'])

    def test_a_new_key_starts_the_record_over(self):
        self._save('qwen3:8b')
        self._save('llama3:8b', token='sk-a-new-key')
        self.assertEqual(set(self._stored()['checks']['models']), {'llama3:8b'})

    def test_testing_the_saved_connection_adds_the_result_to_it(self):
        self._save('qwen3:8b')
        with mock.patch('core.background.submit'):
            run = endpoint_checks.start(self.user, self.project, '', '', 'llama3:8b', stored=True)
        from credentials_core.checks.fake_servers_harness import serving

        with serving(FakeServer(models=LISTED)):
            endpoint_checks.execute(str(run.pk))
        self.assertEqual(self._stored()['checks']['models']['llama3:8b']['verdict'], 'ready')
        self.assertEqual(self._stored()['auth_token'], KEY)

    def test_connecting_the_same_server_with_a_blank_key_leaves_its_key_and_results(self):
        # The create wizard's My model with the key left blank, on a server already connected:
        # blank is "leave it", never "wipe it" -- and the other model's pass stays.
        self._save('qwen3:8b')
        self._save('llama3:8b', token='')
        stored = self._stored()
        self.assertEqual(stored['auth_token'], KEY)
        self.assertEqual(stored['checks']['models']['qwen3:8b']['verdict'], 'ready')
        self.assertEqual(stored['checks']['models']['llama3:8b']['verdict'], 'ready')

    def test_change_with_a_blank_key_tests_and_saves_with_the_key_kept(self):
        # Same server spelled another way (a trailing /v1/), key left blank: the test runs with
        # the stored key against a server that requires it, and the save keeps it.
        from credentials_core.checks.fake_servers_harness import serving

        self._save('qwen3:8b')
        same = f'{SERVER}/v1/'
        with mock.patch('core.background.submit'):
            run = endpoint_checks.start(self.user, self.project, same, '', 'llama3:8b')
        with serving(FakeServer(models=LISTED, key=KEY)):
            endpoint_checks.execute(str(run.pk))
        resp = self.client.put(
            f'/api/devtools/projects/{self.project.id}/endpoint/',
            data=json.dumps(
                {'base_url': same, 'token': '', 'model': 'llama3:8b', 'check_run_id': str(run.pk)}
            ),  # fmt: skip
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(self._stored()['auth_token'], KEY)
        self.assertEqual(self._stored()['checks']['models']['llama3:8b']['verdict'], 'ready')

    def test_a_key_of_only_whitespace_is_blank_and_keeps_the_saved_one(self):
        # The test runs with the kept key (blank after trimming); the save must keep it too.
        from credentials_core.checks.fake_servers_harness import serving

        self._save('qwen3:8b')
        with mock.patch('core.background.submit'):
            run = endpoint_checks.start(self.user, self.project, SERVER, ' ', 'llama3:8b')
        with serving(FakeServer(models=LISTED, key=KEY)):
            endpoint_checks.execute(str(run.pk))
        resp = self.client.put(
            f'/api/devtools/projects/{self.project.id}/endpoint/',
            data=json.dumps({'base_url': SERVER, 'token': ' ', 'model': 'llama3:8b', 'check_run_id': str(run.pk)}),
            content_type='application/json',
        )  # fmt: skip
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(self._stored()['auth_token'], KEY)
        self.assertEqual(self._stored()['checks']['models']['qwen3:8b']['verdict'], 'ready')

    def test_the_first_server_a_project_connects_sets_its_harness_on_the_model_that_passed(self):
        from ..harness import autopick

        self.project.harness = None
        self.project.save(update_fields=['harness'])
        finished_run(self.user, self.project, base_url=SERVER, token=KEY, model='qwen3:8b',
                     fake=FakeServer(models=LISTED))  # fmt: skip
        resp = self.client.put(
            f'/api/devtools/projects/{self.project.id}/endpoint/',
            data=json.dumps({'base_url': SERVER, 'token': KEY, 'model': 'qwen3:8b'}),
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        self.project.refresh_from_db()
        self.assertEqual(self.project.harness.worker_model, 'endpoint/qwen3:8b')
        self.assertEqual(resp[autopick.HEADER], 'qwen3%3A8b')
        # A second server save never replaces it.
        self._save('llama3:8b')
        self.project.refresh_from_db()
        self.assertEqual(self.project.harness.worker_model, 'endpoint/qwen3:8b')

    def test_a_result_for_no_model_is_never_stored_or_read(self):
        stored = {
            'checks': {
                'v': 2,
                'models': {'': {'verdict': 'not_ready'}, 'qwen3:8b': {'verdict': 'ready'}},
            }
        }
        self.assertEqual(list(readiness.tested(stored)), ['qwen3:8b'])
        merged = readiness.merged(stored, SERVER, KEY, '', {'verdict': 'not_ready'})
        self.assertNotIn('', merged['models'])

    def test_a_test_that_cannot_reach_the_server_stops_the_older_pass(self):
        # A model that passed, tested again with the server down, must not keep reading as ready.
        import httpx

        from credentials_core.checks.fake_servers_harness import serving

        self._save('qwen3:8b')
        self.assertEqual(self._stored()['checks']['models']['qwen3:8b']['verdict'], 'ready')

        def down(request):
            raise httpx.ConnectError('refused', request=request)

        with mock.patch('core.background.submit'):
            run = endpoint_checks.start(self.user, self.project, '', '', 'qwen3:8b', stored=True)
        with serving(down):
            endpoint_checks.execute(str(run.pk))
        self.assertNotIn(
            self._stored()['checks']['models']['qwen3:8b']['verdict'],
            ('ready', 'ready_with_warnings'),
        )

    def test_the_result_is_on_the_connection_before_the_run_reads_finished(self):
        # Review #942 (2): the panel re-reads the connection ONCE when it sees the run end,
        # so a run marked done before the record landed left the chip on "Not tested".
        from credentials_core.checks.fake_servers_harness import serving

        from ..models import EndpointCheckRun

        self._save('qwen3:8b')
        with mock.patch('core.background.submit'):
            run = endpoint_checks.start(self.user, self.project, '', '', 'llama3:8b', stored=True)
        real, seen = endpoint_checks.record_on_connection, []

        def record(*args):
            seen.append(EndpointCheckRun.objects.get(pk=run.pk).state)
            real(*args)

        with (
            serving(FakeServer(models=LISTED)),
            mock.patch.object(endpoint_checks, 'record_on_connection', record),
        ):
            endpoint_checks.execute(str(run.pk))
        self.assertEqual(seen, ['running'])
        self.assertEqual(EndpointCheckRun.objects.get(pk=run.pk).state, 'done')
        self.assertEqual(self._stored()['checks']['models']['llama3:8b']['verdict'], 'ready')

    def test_a_connection_with_no_record_has_every_model_untested(self):
        credential = ProjectCredential.objects.create(project=self.project)
        credential.endpoint = {'base_url': SERVER, 'auth_token': KEY, 'models': list(LISTED)}
        credential.save()
        self.project.refresh_from_db()
        self.assertTrue(all('untested' in caps for caps in self._rows().values()))
        self.assertNotEqual(vendor_route.untested(self.project, 'endpoint/llama3:8b'), '')

    def test_the_one_gate_every_call_to_the_server_passes_refuses_an_untested_model(self):
        from llm_core.providers.vendor_complete import VendorRefused

        self._save('qwen3:8b')
        vendor_route.target(self.project, 'endpoint', model='endpoint/qwen3:8b')
        with self.assertRaises(VendorRefused):
            vendor_route.target(self.project, 'endpoint', model='endpoint/llama3:8b')

    def test_the_router_never_picks_and_never_runs_an_untested_model(self):
        from .. import agents_router

        self._save('qwen3:8b')
        listed = [{'id': 'llama3:8b-instant', 'name': 'x'}, {'id': 'qwen3:8b', 'name': 'q'}]
        with mock.patch.object(agents_login.agent_models, 'fetch', return_value=listed):
            agents_login.list_models(execution.of_project(self.project), 'endpoint', refresh=True)
            self.assertNotEqual(
                agents_router.fast(execution.of_project(self.project), 'endpoint', ''),
                'llama3:8b-instant',
            )
            agent = mock.Mock(project=self.project, provider='endpoint', model='llama3:8b-instant')
            with self.assertRaisesRegex(ValueError, "hasn't passed Test server"):
                agents_router.classify(agent, {'routes': [], 'model': 'llama3:8b-instant'}, 'hi')


@override_settings(CREDENTIAL_ENCRYPTION_KEY=_PRIMARY_KEY)
class TheWorkspacesServer(TestCase):
    def setUp(self):
        from ..factories import workspace_for

        self.user = User.objects.create_user('rd_w', 'w@test.com', 'pw')
        self.ws = workspace_for(self.user)
        self.client.force_login(self.user)
        dns = mock.patch('socket.getaddrinfo', side_effect=public_dns)
        dns.start()
        self.addCleanup(dns.stop)
        self.url = f'/api/devtools/workspaces/{self.ws.id}/endpoint/'

    def _test(self, base_url, token, model):
        from credentials_core.checks.fake_servers_harness import serving

        with mock.patch('core.background.submit'):
            run = endpoint_checks.start(self.user, None, base_url, token, model, workspace=self.ws)
        with serving(FakeServer(models=LISTED, key=KEY)):
            endpoint_checks.execute(str(run.pk))
        return str(run.pk)

    def _put(self, base_url, token, model, run):
        return self.client.put(self.url, data=json.dumps(
            {'base_url': base_url, 'token': token, 'model': model, 'check_run_id': run}), content_type='application/json')  # fmt: skip

    def test_change_with_a_blank_key_tests_and_saves_with_the_key_kept(self):
        from ..models import WorkspaceCredential

        self.assertEqual(
            self._put(SERVER, KEY, 'qwen3:8b', self._test(SERVER, KEY, 'qwen3:8b')).status_code, 200
        )
        same = f'{SERVER}/v1/'
        resp = self._put(same, '', 'llama3:8b', self._test(same, '', 'llama3:8b'))
        self.assertEqual(resp.status_code, 200, resp.content)
        stored = WorkspaceCredential.of(self.ws).endpoint
        self.assertEqual(stored['auth_token'], KEY)
        self.assertEqual(stored['checks']['models']['llama3:8b']['verdict'], 'ready')
