"""Test server's run on both planes: the desktop thread pool and a celery worker take the same
task with the same argument — the run id, never the key — and the key is wiped however the
run ends (R554).

    infra/scripts/backend_tests.sh devtools.tests.test_endpoint_checks_task
    SQLITE_LANE_ALL=1 infra/scripts/backend_tests_sqlite.sh devtools.tests.test_endpoint_checks_task
"""

import json
import socket
from unittest import mock

from cryptography.fernet import Fernet
from django.contrib.auth.models import User
from django.test import TestCase, TransactionTestCase, override_settings, tag

from core import background, boot_sweep
from core.models import BackgroundJob
from credentials_core.checks.fake_servers_harness import KEY, FakeServer, serving

from .. import endpoint_checks
from ..factories import mkproject
from ..models import EndpointCheckRun
from ..tasks import run_endpoint_checks

_PRIMARY_KEY = Fernet.generate_key().decode()
SERVER = 'https://gpu-01.acme.example'
_PUBLIC = [(socket.AF_INET, socket.SOCK_STREAM, 6, '', ('93.184.216.34', 443))]


def _served():
    return mock.patch('socket.getaddrinfo', return_value=_PUBLIC), serving(FakeServer(key=KEY))


@tag('desktop')
@override_settings(CREDENTIAL_ENCRYPTION_KEY=_PRIMARY_KEY, BACKGROUND_BACKEND='threads')
class OnTheDesktopThreadPool(TransactionTestCase):
    def setUp(self):
        self.user = User.objects.create_user('tk_a', 'a@test.com', 'pw')
        self.project = mkproject(name='A', github_repo='a/a', owner=self.user)

    def tearDown(self):
        background.shutdown(wait=True)

    def test_the_run_finishes_in_the_background_and_the_key_is_gone(self):
        dns, fake = _served()
        with (
            dns,
            fake,
            mock.patch.object(endpoint_checks.local_box, 'runs_here', return_value=False),
        ):
            run = endpoint_checks.start(self.user, self.project, SERVER, KEY, '')
            background.shutdown(wait=True)
        run.refresh_from_db()
        self.assertEqual(run.state, 'done', run.report)
        self.assertEqual(run.report['verdict'], 'ready')
        self.assertIsNone(run.secret_enc)
        job = BackgroundJob.objects.get(task='devtools.tasks.run_endpoint_checks')
        self.assertEqual(job.args, [str(run.pk)])
        self.assertNotIn(KEY, json.dumps(job.args) + json.dumps(job.kwargs))

    def test_a_restart_fails_the_run_and_wipes_the_key(self):
        run = EndpointCheckRun.objects.create(
            started_by=self.user, kind='k', fingerprint='f', state='running', secret_enc=b'x'
        )
        with mock.patch.object(boot_sweep.background, 'boot_id', return_value='new-boot'):
            counts = boot_sweep.run(tasks={})
        run.refresh_from_db()
        self.assertEqual((run.state, run.secret_enc), ('failed', None))
        self.assertEqual(counts['check_runs_failed'], 1)
        self.assertEqual(
            boot_sweep.decide('devtools.tasks.run_endpoint_checks', 'running', 1)[0],
            boot_sweep.FAIL,
        )


@override_settings(CREDENTIAL_ENCRYPTION_KEY=_PRIMARY_KEY, BACKGROUND_BACKEND='celery')
class OnACeleryWorker(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('tk_c', 'c@test.com', 'pw')
        self.project = mkproject(name='C', github_repo='c/c', owner=self.user)

    def test_it_is_enqueued_with_the_run_id_only(self):
        with mock.patch.object(run_endpoint_checks, 'delay') as delay:
            run = endpoint_checks.start(self.user, self.project, SERVER, KEY, '')
        delay.assert_called_once_with(str(run.pk))

    def test_the_worker_runs_it_to_the_end(self):
        with mock.patch.object(run_endpoint_checks, 'delay'):
            run = endpoint_checks.start(self.user, self.project, SERVER, KEY, '')
        dns, fake = _served()
        with dns, fake:
            run_endpoint_checks(str(run.pk))
        run.refresh_from_db()
        self.assertEqual(run.state, 'done')
        self.assertEqual(len(run.results), 24)
        self.assertIsNone(run.secret_enc)

    def test_a_crash_fails_the_run_and_still_wipes_the_key(self):
        with mock.patch.object(run_endpoint_checks, 'delay'):
            run = endpoint_checks.start(self.user, self.project, SERVER, KEY, '')
        with mock.patch.object(endpoint_checks.checks, 'run', side_effect=RuntimeError('x')):
            run_endpoint_checks(str(run.pk))
        run.refresh_from_db()
        self.assertEqual((run.state, run.secret_enc), ('failed', None))

    def test_the_stop_flag_written_mid_run_is_never_overwritten(self):
        with mock.patch.object(run_endpoint_checks, 'delay'):
            run = endpoint_checks.start(self.user, self.project, SERVER, KEY, '')
        real = endpoint_checks.checks.run

        def stop_midway(ctx, on_result):
            def on(row):
                on_result(row)
                if row['id'] == 'plain_reply':
                    endpoint_checks.cancel(run)

            return real(ctx, on)

        dns, fake = _served()
        with (
            dns,
            fake,
            mock.patch.object(endpoint_checks.checks, 'run', stop_midway),
            mock.patch.object(endpoint_checks, 'CANCEL_POLL_S', 0),
        ):
            run_endpoint_checks(str(run.pk))
        run.refresh_from_db()
        self.assertTrue(run.cancel_requested)
        self.assertEqual(run.state, 'cancelled')
        self.assertEqual(run.results['tool_call']['reason'], 'Stopped')
