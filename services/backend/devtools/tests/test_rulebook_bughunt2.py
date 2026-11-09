"""Bughunter round 2: concurrency single-flight."""

import threading

from django.contrib.auth.models import User
from django.core.management import call_command
from django.db import connections
from django.test import TransactionTestCase

from ..factories import give_anthropic, give_github, mkproject
from ..models import ProjectCredential, ProjectRulebook, RunnerToken


def _make_creds_valid(project):
    give_github(project, 'ghp_test', validated=True)
    give_anthropic(project, 'sk-ant-test', validated=True)
    return ProjectCredential.objects.get_or_create(project=project)[0]


class NextScanConcurrencyTest(TransactionTestCase):
    """Two simultaneous next-scan claims on the SAME pending rulebook → exactly ONE wins."""

    def setUp(self):
        # A TransactionTestCase flushes the migration-seeded built-ins; put them back.
        call_command('seed_harnesses', verbosity=0)
        self.user = User.objects.create_user('cc_u', 'cc@t.com', 'pw')
        self.project = mkproject(harness_id='claude', name='P', github_repo='o/r', owner=self.user)
        _make_creds_valid(self.project)
        self.rb = ProjectRulebook.objects.create(project=self.project, scan_state='pending')
        self.token = RunnerToken.objects.create(project=self.project).token

    def test_two_concurrent_claims_single_flight(self):
        results = []
        barrier = threading.Barrier(2)

        def claim():
            barrier.wait()
            try:
                r = self.client.get(
                    '/api/devtools/runner/next-scan/', HTTP_AUTHORIZATION=f'Bearer {self.token}'
                )
                results.append(
                    (r.status_code, r.json().get('scan_id') if r.status_code == 200 else None)
                )
            finally:
                connections.close_all()

        t1 = threading.Thread(target=claim)
        t2 = threading.Thread(target=claim)
        t1.start()
        t2.start()
        t1.join()
        t2.join()

        winners = [r for r in results if r[0] == 200 and r[1]]
        print(f'\n[CONC] results={results}')
        self.assertEqual(len(winners), 1, f'single-flight violated: {results}')
        self.rb.refresh_from_db()
        self.assertEqual(self.rb.scan_state, 'scanning')
        self.assertEqual(self.rb.scan_attempts, 1, 'attempts incremented more than once')
