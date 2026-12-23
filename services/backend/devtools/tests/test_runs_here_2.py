"""A project on this computer: what its checklist says is what its buttons do.

The rule each test holds: a step offers only an action that will be accepted, and says
`done` or healthy only when the thing would work now. (`test_runs_here` has the routes
themselves and the hosted twin's unchanged answers.)

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_runs_here_2
"""

from datetime import timedelta

from django.test import tag

from .. import rulebook_scan
from ..factories import give_anthropic
from ..models import Project, ProjectRulebook
from . import test_runs_here as base

REJECTED = 'Anthropic rejected the API key (authentication failed).'


@tag('desktop')
class ChecklistAndActionsAgree(base._Here):
    def keyed(self, **fields):
        project = self.here(name='Keyed', access=Project.ModelAccess.API_KEY, **fields)
        ProjectRulebook.objects.create(project=project, scan_state='pending')
        return project

    # ── a failed scan ────────────────────────────────────────────────────────────
    def test_retry_is_not_offered_once_the_model_credential_is_gone(self):
        self.rb.scan_state, self.rb.scan_error = 'failed', 'scan timed out'
        self.rb.save()
        _, steps = self.steps()
        step = steps['rulebook']
        self.assertEqual((step['state'], step['action']), ('failed', None))
        self.assertEqual(step['reason'], 'Connect model access first, then try again.')
        # ... and the route the button would have pressed does refuse.
        self.assertEqual(self.post(self.project, 'rulebook/rescan/').status_code, 409)
        self.store_subscription(self.project)
        _, steps = self.steps()
        self.assertEqual(steps['rulebook']['action'], 'retry_rulebook')
        self.assertEqual(self.post(self.project, 'rulebook/rescan/').status_code, 200)

    # ── a rulebook that is turned off ────────────────────────────────────────────
    def test_regenerate_is_refused_while_the_rulebook_is_off(self):
        self.store_subscription(self.project)
        self.rb.scan_state = 'ready'
        self.rb.save()
        Project.objects.filter(pk=self.project.pk).update(rulebook_enabled=False)
        res = self.post(self.project, 'rulebook/rescan/')
        self.assertEqual(res.status_code, 409, res.content)
        self.assertIn('turned off', res.json()['detail'])
        self.rb.refresh_from_db()
        self.assertEqual(self.rb.scan_state, 'ready')

    def test_a_scan_queued_before_it_was_turned_off_does_not_say_queued(self):
        self.store_subscription(self.project)
        self.worker_seen()
        Project.objects.filter(pk=self.project.pk).update(rulebook_enabled=False)
        body = self.get(self.project, 'rulebook/').json()
        self.assertEqual(
            (body['scan_state'], body['scan_status']), ('pending', 'Turned off for this project')
        )
        self.assertEqual(self.next_scan(self.project).status_code, 204)

    # ── a key that is stored but did not pass its check ──────────────────────────
    def test_a_key_that_failed_its_check_runs_nothing_and_every_surface_says_so(self):
        project = self.keyed()
        give_anthropic(project, validated=False, error=REJECTED)
        _, steps = self.steps(project)
        step = steps['credentials']
        self.assertEqual((step['state'], step['title']), ('todo', 'Check your API key'))
        self.assertEqual(step['detail'], f'API key · Rejected — {REJECTED}')
        self.assertEqual(self.next_scan(project).status_code, 204)
        self.assertEqual(self.post(project, 'rulebook/rescan/').status_code, 409)

    def test_once_the_key_passes_its_check_the_scan_proceeds_with_no_github(self):
        project = self.keyed()
        give_anthropic(project, validated=True)
        _, steps = self.steps(project)
        self.assertEqual(
            (steps['credentials']['state'], steps['credentials']['detail']),
            ('done', 'API key · Working'),
        )
        self.assertEqual(self.next_scan(project).status_code, 200)

    # ── the worker ───────────────────────────────────────────────────────────────
    def test_the_rulebook_sentence_stops_saying_queued_within_a_minute_of_the_worker_going(self):
        self.store_subscription(self.project)
        rulebook_scan.queue(self.project)
        self.worker_seen(ago=timedelta(seconds=30))
        self.assertEqual(self.get(self.project, 'rulebook/').json()['scan_status'], 'Queued')
        self.worker_seen(ago=timedelta(seconds=61))
        body = self.get(self.project, 'rulebook/').json()
        self.assertNotEqual(body['scan_status'], 'Queued')
        # Its unit is still on the queue: queueing again would change nothing.
        self.assertFalse(body['pending_stale'])
