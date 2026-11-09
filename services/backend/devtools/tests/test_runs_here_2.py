"""A project on this computer: what its checklist says is what its buttons do.

The rule each test holds: a step offers only an action that will be accepted, and says
`done` or healthy only when the thing would work now. (`test_runs_here` has the routes
themselves and the hosted twin's unchanged answers.)

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_runs_here_2
"""

from datetime import timedelta
from unittest.mock import patch

from django.test import tag
from django.utils import timezone

from .. import api, local_box
from ..factories import give_anthropic, give_github, mkproject
from ..models import DevToolsTicket, Project, ProjectRulebook, RunnerToken
from . import test_runs_here as base

REJECTED = 'Anthropic rejected the API key (authentication failed).'


@tag('desktop')
class ChecklistAndActionsAgree(base._Here):
    def keyed(self, **fields):
        project = self.here(name='Keyed', access=Project.ModelAccess.API_KEY, **fields)
        ProjectRulebook.objects.create(project=project, scan_state='pending')
        return project

    def ticket(self, project, tid='T-1'):
        return DevToolsTicket.objects.create(
            id=tid,
            type='feature',
            prerequisites=[],
            what_to_do='do',
            acceptance_criteria=[],
            owner=self.user,
            project=project,
            status='ready',
        )

    def press_run(self, project, tid):
        return self.client.post(f'/api/devtools/tickets/{tid}/run/?project_id={project.id}')

    def claim(self, project):
        token = RunnerToken.objects.get_or_create(project=project)[0].token
        return self.client.get(
            '/api/devtools/runner/next-job-v2/', HTTP_AUTHORIZATION=f'Bearer {token}'
        )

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
        self.polled()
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
        self.ticket(project)
        _, steps = self.steps(project)
        step = steps['credentials']
        self.assertEqual((step['state'], step['title']), ('todo', 'Check your API key'))
        self.assertEqual(step['detail'], f'API key · Rejected — {REJECTED}')
        self.assertEqual(self.next_scan(project).status_code, 204)
        self.assertEqual(self.post(project, 'rulebook/rescan/').status_code, 409)
        blocked = self.press_run(project, 'T-1')
        self.assertEqual(blocked.status_code, 403, blocked.content)
        self.assertIn('connect the model access', blocked.json()['detail'])
        self.assertNotIn('GitHub', blocked.json()['detail'])
        # A ticket queued some other way is not handed to the runner either.
        DevToolsTicket.objects.filter(pk='T-1').update(status='queued')
        self.assertEqual(self.claim(project).status_code, 204)

    def test_once_the_key_passes_its_check_all_three_proceed_with_no_github(self):
        project = self.keyed()
        give_anthropic(project, validated=True)
        self.ticket(project)
        _, steps = self.steps(project)
        self.assertEqual(
            (steps['credentials']['state'], steps['credentials']['detail']),
            ('done', 'API key · Working'),
        )
        self.assertEqual(self.press_run(project, 'T-1').status_code, 200)
        self.assertEqual(self.claim(project).status_code, 200)
        self.assertEqual(self.next_scan(project).status_code, 200)

    def test_with_no_model_access_a_ticket_does_not_start(self):
        self.ticket(self.project)
        self.assertEqual(self.press_run(self.project, 'T-1').status_code, 403)
        self.store_subscription(self.project)
        self.assertEqual(self.press_run(self.project, 'T-1').status_code, 200)
        self.assertEqual(self.claim(self.project).status_code, 200)

    def test_the_hosted_twin_keeps_its_ungated_run(self):
        # No box marked this computer: the gate is the setting's alone, off here as on any
        # server that has not turned it on.
        twin = mkproject(
            owner=self.user, name='Twin', execution_mode=base.LOCAL, model_access='api_key'
        )
        give_github(twin, validated=True)
        self.assertFalse(api._run_gate_enforced(twin))
        self.ticket(twin, 'T-2')
        self.assertEqual(self.press_run(twin, 'T-2').status_code, 200)

    # ── the runner pane ──────────────────────────────────────────────────────────
    def test_a_runner_here_is_stamped_often_enough_to_be_missed_within_a_minute(self):
        token = RunnerToken.objects.get_or_create(project=self.project)[0]
        url, auth = (
            '/api/devtools/runner/next-scan/',
            {'HTTP_AUTHORIZATION': f'Bearer {token.token}'},
        )
        eleven_ago = timezone.now() - timedelta(seconds=11)
        RunnerToken.objects.filter(pk=token.pk).update(last_seen_at=eleven_ago)
        self.client.get(url, **auth)
        token.refresh_from_db()
        self.assertGreater(token.last_seen_at, eleven_ago)
        # Inside the ten seconds the poll writes nothing.
        with patch.object(local_box, 'RUNNER_SEEN_EVERY', timedelta(hours=1)):
            stamped = token.last_seen_at
            self.client.get(url, **auth)
            token.refresh_from_db()
            self.assertEqual(token.last_seen_at, stamped)

    def test_a_fleet_runner_keeps_its_five_minute_stamp(self):
        cloud = mkproject(owner=self.user, name='Cloud', github_repo='o/r')
        token = RunnerToken.objects.create(project=cloud)
        a_minute_ago = timezone.now() - timedelta(minutes=1)
        RunnerToken.objects.filter(pk=token.pk).update(last_seen_at=a_minute_ago)
        self.client.get(
            '/api/devtools/runner/next-scan/', HTTP_AUTHORIZATION=f'Bearer {token.token}'
        )
        token.refresh_from_db()
        self.assertEqual(token.last_seen_at, a_minute_ago)

    def test_the_rulebook_sentence_and_the_pane_stop_saying_live_together(self):
        self.store_subscription(self.project)
        self.polled(ago=timedelta(seconds=30))
        self.assertTrue(self.get(self.project, 'runner/').json()['up'])
        self.assertEqual(self.get(self.project, 'rulebook/').json()['scan_status'], 'Queued')
        self.polled(ago=timedelta(seconds=61))
        self.assertFalse(self.get(self.project, 'runner/').json()['up'])
        body = self.get(self.project, 'rulebook/').json()
        self.assertTrue(body['pending_stale'])
        self.assertNotEqual(body['scan_status'], 'Queued')
