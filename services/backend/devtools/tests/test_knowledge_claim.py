"""KB v1, injection surface 3: the runner claim and what it stamps
(docs/private/VERTICALS_TO_KNOWLEDGE_PLAN.md §2.4, R113).

Both claim endpoints ship the blessed block, and `RunJob.injected_context` records what was
INJECTED — never what was AVAILABLE. That distinction is the whole point of the field: with
an over-budget KB the entries the renderer dropped must not appear in the provenance, and
the TEXT is copied rather than referenced, because an id stops naming anything once the
entry is reworded or deleted and "what did this run see" is asked after the fact.

`InjectedLessonProvenanceTest` is the lesson half of the same field, and the same bug one
layer over: recalled ≠ injected, so under shadow/off the runner observes ids without
recording them as injected. That is the shadow-mode bug generalised, and this is where it
would silently reappear.
"""

import json as _json

from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone

from ..factories import mkproject
from ..harness.knowledge import _entry
from ..knowledge import KB_HEADING, KB_MAX_ENTRIES
from ..models import DevToolsTicket, ProjectKnowledge, Run, RunJob, RunnerToken


# ───────────── injection surface 3: the runner claim + provenance ───────────
def _queued_ticket(project, owner, tid):
    return DevToolsTicket.objects.create(
        id=tid,
        project=project,
        owner=owner,
        status='queued',
        what_to_do='do',
        acceptance_criteria='ac',
    )


class ClaimInjectionTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('maintainer', 'f@t.com', 'pw')
        self.project = mkproject(name='P', owner=self.user, github_repo='o/r')
        self.token = RunnerToken.objects.create(project=self.project)

    def _claim(self, path='/api/devtools/runner/next-job/'):
        return self.client.get(path, HTTP_AUTHORIZATION=f'Bearer {self.token.token}')

    def test_claim_payload_carries_the_block_and_stamps_what_was_injected(self):
        e1 = _entry(self.project, self.user, 'Users are retail investors.', position=0)
        _entry(
            self.project,
            self.user,
            'not this one',
            position=1,
            status=ProjectKnowledge.Status.RETIRED,
        )
        _queued_ticket(self.project, self.user, 'T-1')
        for path in ('/api/devtools/runner/next-job/', '/api/devtools/runner/next-job-v2/'):
            with self.subTest(path=path):
                Run.objects.all().delete()
                RunJob.objects.all().delete()
                DevToolsTicket.objects.filter(id='T-1').update(status='queued')
                resp = self._claim(path)
                self.assertEqual(resp.status_code, 200)
                body = resp.json()
                self.assertIn(KB_HEADING, body['knowledge_block'])
                self.assertIn('Users are retail investors.', body['knowledge_block'])
                self.assertNotIn('not this one', body['knowledge_block'])
                job = RunJob.objects.get(id=body['job_id'])
                self.assertEqual(
                    job.injected_context,
                    {
                        'kb_ids': [e1.id],
                        # The TEXT is copied, not just referenced: an id stops naming
                        # anything once the entry is reworded or deleted, and "what did this
                        # run see" is asked after the fact, usually after an edit.
                        'kb_texts': ['Users are retail investors.'],
                        'lesson_ids': [],
                    },
                )

    def test_run_status_surfaces_the_injected_context(self):
        # Stamping provenance nobody can read leaves R113 unmet — "the run names its
        # injected entries" is a claim about what a human can SEE.
        e1 = _entry(self.project, self.user, 'Scale target is 10k concurrent users.')
        _queued_ticket(self.project, self.user, 'T-9')
        claim = self._claim()
        self.assertEqual(claim.status_code, 200)
        self.client.force_login(self.user)
        resp = self.client.get(
            f'/api/devtools/tickets/T-9/run-status/?project_id={self.project.id}'
        )
        self.assertEqual(resp.status_code, 200, resp.content[:300])
        ctx = resp.json()['injected_context']
        self.assertEqual(ctx['kb_ids'], [e1.id])
        self.assertEqual(ctx['kb_texts'], ['Scale target is 10k concurrent users.'])

    def test_recorded_text_survives_the_entry_being_deleted(self):
        _entry(self.project, self.user, 'Never charge the free tier.')
        _queued_ticket(self.project, self.user, 'T-8')
        job_id = self._claim().json()['job_id']
        ProjectKnowledge.objects.all().delete()
        job = RunJob.objects.get(id=job_id)
        self.assertEqual(job.injected_context['kb_texts'], ['Never charge the free tier.'])

    def test_empty_kb_ships_an_empty_block_and_an_empty_stamp(self):
        _queued_ticket(self.project, self.user, 'T-1')
        resp = self._claim()
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()['knowledge_block'], '')
        job = RunJob.objects.get(id=resp.json()['job_id'])
        self.assertEqual(job.injected_context, {'kb_ids': [], 'kb_texts': [], 'lesson_ids': []})

    def test_stamped_ids_are_the_injected_ids_not_the_available_ids(self):
        # The whole point of the field: with an over-budget KB, the entries the renderer
        # dropped must NOT appear in the provenance. "Available" is not "injected".
        for i in range(KB_MAX_ENTRIES):
            _entry(self.project, self.user, f'{i:03d} ' + 'x' * 290, position=i)
        _queued_ticket(self.project, self.user, 'T-1')
        resp = self._claim()
        body = resp.json()
        job = RunJob.objects.get(id=body['job_id'])
        kb_ids = job.injected_context['kb_ids']
        self.assertLess(len(kb_ids), KB_MAX_ENTRIES, 'fixture must exceed the budget')
        self.assertIn('[knowledge truncated:', body['knowledge_block'])
        rendered = {
            int(r.split(' ')[0])
            for r in [l[2:] for l in body['knowledge_block'].split('\n') if l.startswith('- ')]
        }
        stamped = {int(ProjectKnowledge.objects.get(id=i).text.split(' ')[0]) for i in kb_ids}
        self.assertEqual(stamped, rendered)


class InjectedLessonProvenanceTest(TestCase):
    """The lesson half of injected_context. Recalled ≠ injected: under shadow/off the
    runner recalls for observation only, so those ids must NOT be recorded as injected —
    that is the shadow-mode bug, and this field is where it would silently reappear."""

    def setUp(self):
        self.user = User.objects.create_user('maintainer', 'f@t.com', 'pw')
        self.project = mkproject(name='P', owner=self.user, github_repo='o/r')
        self.token = RunnerToken.objects.create(project=self.project)

    def _complete(self, mode):
        ticket = _queued_ticket(self.project, self.user, f'T-{mode}')
        run = Run.objects.create(
            owner=self.user,
            project=self.project,
            status=Run.Status.RUNNING,
            reasoningbank_mode=mode,
            started_at=timezone.now(),
        )
        job = RunJob.objects.create(
            run=run,
            ticket=ticket,
            owner=self.user,
            project=self.project,
            status=RunJob.Status.RUNNING,
            injected_context={'kb_ids': [7], 'kb_texts': ['x'], 'lesson_ids': []},
        )
        resp = self.client.post(
            f'/api/devtools/runner/jobs/{job.id}/complete/',
            data=_json.dumps({'status': 'done', 'recalled_lesson_ids': [11, 12]}),
            content_type='application/json',
            HTTP_AUTHORIZATION=f'Bearer {self.token.token}',
        )
        self.assertEqual(resp.status_code, 200, resp.content[:300])
        job.refresh_from_db()
        return job

    def test_mode_on_records_the_lessons_that_were_in_the_prompt(self):
        job = self._complete('on')
        self.assertEqual(
            job.injected_context, {'kb_ids': [7], 'kb_texts': ['x'], 'lesson_ids': [11, 12]}
        )

    def test_shadow_mode_records_no_injected_lessons(self):
        job = self._complete('shadow')
        self.assertEqual(job.injected_context['lesson_ids'], [])
        self.assertEqual(job.recalled_lesson_ids, [11, 12])  # still observed, just not injected
        self.assertEqual(job.injected_context['kb_ids'], [7])  # claim-time stamp survives

    def test_off_mode_records_no_injected_lessons(self):
        self.assertEqual(self._complete('off').injected_context['lesson_ids'], [])
