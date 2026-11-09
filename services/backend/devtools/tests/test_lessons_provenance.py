"""complete_job — recalled_lesson_ids provenance.

The ids a job was actually given are recorded ON THE JOB when it completes, which is what
later lets a capture batch be judged against what the run really saw (test_lessons_grounding).
Absent, the field defaults to empty rather than null.
"""

import json as _json

from django.contrib.auth.models import User
from django.test import Client, TestCase

from ..factories import mkproject
from ..models import DevToolsTicket, Run, RunJob, RunnerToken


# ───────────────────────── complete_job provenance ──────────────────────────
class CompleteJobRecalledIdsTest(TestCase):
    def setUp(self):
        self.client = Client()
        self.user = User.objects.create_user('u', 'u@t.com', 'pw')
        self.project = mkproject(harness=None, name='P', owner=self.user)
        self.token = RunnerToken.objects.create(project=self.project).token
        self.run = Run.objects.create(owner=self.user, project=self.project)
        self.ticket = DevToolsTicket.objects.create(
            id='T1',
            agent='a',
            type='t',
            what_to_do='x',
            status=DevToolsTicket.Status.IN_PROGRESS,
            owner=self.user,
            project=self.project,
        )
        self.job = RunJob.objects.create(
            run=self.run,
            ticket=self.ticket,
            owner=self.user,
            project=self.project,
            status=RunJob.Status.RUNNING,
        )

    def _complete(self, payload):
        return self.client.post(
            f'/api/devtools/runner/jobs/{self.job.id}/complete/',
            data=_json.dumps(payload),
            content_type='application/json',
            HTTP_AUTHORIZATION=f'Bearer {self.token}',
        )

    def test_recalled_lesson_ids_persisted(self):
        resp = self._complete({'status': 'done', 'recalled_lesson_ids': [11, 22, 33]})
        self.assertEqual(resp.status_code, 200, resp.content)
        self.job.refresh_from_db()
        self.assertEqual(self.job.recalled_lesson_ids, [11, 22, 33])

    def test_recalled_lesson_ids_default_empty(self):
        resp = self._complete({'status': 'done'})
        self.assertEqual(resp.status_code, 200, resp.content)
        self.job.refresh_from_db()
        self.assertEqual(self.job.recalled_lesson_ids, [])
