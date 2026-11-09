"""Structural PR-URL plumbing (CompleteJobRequest.pr_url → RunJob.pr_url → Run.pr_url).

The runner sends the PR link with the Phase-1 completion POST; complete_job stamps it
on the job and denormalizes the first non-empty job pr_url onto the Run when it flips
terminal. The field is additive + optional: an old runner that omits it must keep
working unchanged (version skew), and branch delivery-mode / failed runs leave it blank.
"""

import json

from django.contrib.auth.models import User
from django.test import TestCase

from devtools.models import DevToolsTicket, Run, RunJob, RunnerToken

from ..factories import mkproject

PR_URL = 'https://github.com/octo/hello/pull/42'


class CompleteJobPrUrlTests(TestCase):
    def setUp(self):
        self.user = User.objects.create(username='u1')
        self.project = mkproject(
            harness=None,
            owner=self.user,
            name='p',
            github_repo='octo/hello',
        )
        self.token = RunnerToken.objects.create(project=self.project)
        self.run = Run.objects.create(
            owner=self.user,
            project=self.project,
            status=Run.Status.RUNNING,
        )

    def _job(self, tid='T-1'):
        ticket = DevToolsTicket.objects.create(
            id=tid,
            project=self.project,
            owner=self.user,
            status='in_progress',
            what_to_do='do',
            acceptance_criteria='ac',
        )
        return RunJob.objects.create(
            run=self.run,
            ticket=ticket,
            owner=self.user,
            project=self.project,
            status=RunJob.Status.RUNNING,
        )

    def _complete(self, job, payload):
        return self.client.post(
            f'/api/devtools/runner/jobs/{job.id}/complete/',
            data=json.dumps(payload),
            content_type='application/json',
            HTTP_AUTHORIZATION=f'Bearer {self.token.token}',
        )

    def test_complete_with_pr_url_stamps_job_and_run(self):
        job = self._job()
        resp = self._complete(job, {'status': 'done', 'pr_url': PR_URL})
        self.assertEqual(resp.status_code, 200)
        job.refresh_from_db()
        self.run.refresh_from_db()
        self.assertEqual(job.pr_url, PR_URL)
        self.assertEqual(self.run.status, Run.Status.DONE)
        self.assertEqual(self.run.pr_url, PR_URL)

    def test_complete_without_pr_url_old_runner_still_works(self):
        # Version skew: an old runner's payload has no pr_url key at all.
        job = self._job()
        resp = self._complete(job, {'status': 'done'})
        self.assertEqual(resp.status_code, 200)
        job.refresh_from_db()
        self.run.refresh_from_db()
        self.assertEqual(job.pr_url, '')
        self.assertEqual(self.run.status, Run.Status.DONE)
        self.assertEqual(self.run.pr_url, '')

    def test_run_pr_url_denormalized_only_at_terminal_transition(self):
        # Two jobs, one PR per batch: the job that carries the pr_url may finish
        # first or last — the Run picks it up when (and only when) it flips terminal.
        job1, job2 = self._job('T-1'), self._job('T-2')
        self._complete(job1, {'status': 'done', 'pr_url': PR_URL})
        self.run.refresh_from_db()
        self.assertEqual(self.run.status, Run.Status.RUNNING)  # job2 still running
        self.assertEqual(self.run.pr_url, '')
        self._complete(job2, {'status': 'done'})
        self.run.refresh_from_db()
        self.assertEqual(self.run.status, Run.Status.DONE)
        self.assertEqual(self.run.pr_url, PR_URL)

    def test_failed_run_keeps_pr_url_blank(self):
        job = self._job()
        resp = self._complete(job, {'status': 'failed'})
        self.assertEqual(resp.status_code, 200)
        self.run.refresh_from_db()
        self.assertEqual(self.run.status, Run.Status.FAILED)
        self.assertEqual(self.run.pr_url, '')
