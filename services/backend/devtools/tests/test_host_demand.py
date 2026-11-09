"""R428: a queued ticket in a box workspace runs on that project's box, and only there.

Ticket and scan units are derived at claim time (`devtools/host_demand.py`), never enqueued:

  * a queued ticket on a box project is claimed by ITS box, never by another box in the same
    workspace;
  * nothing is derived with the flag off, a fleet workspace, or a protocol-1 agent;
  * a ticket the runner could not claim (a prerequisite not done) derives nothing, and a
    runner that left idle is not restarted until a new ticket is queued;
  * two claims for one project give one unit;
  * H7 hands a held ticket unit the SAME runner token `/runner/next-job-v2/` accepts, no-store,
    and 409s another box and a setup unit;
  * a scan is derived exactly when `/runner/next-scan/` would hand it out.

DB-GATED: Django TestCases needing Postgres.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_host_demand
"""

import os

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from datetime import timedelta
from itertools import count

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.utils import timezone

from devtools import host_demand
from devtools import host_work as hw
from devtools.factories import (
    attach_box,
    give_anthropic,
    give_github,
    mint_host,
    mkproject,
    project_connections,
)
from devtools.models import DevToolsTicket, HostWork, Project, ProjectRulebook, Workspace

KINDS = 'setup,tickets,rulebook_scan'
_ids = count(1)


@override_settings(VARIC_BOX_EXECUTION=True)
class DemandTestCase(TestCase):
    def setUp(self):
        self.user = User.objects.create(username='dev')
        self.project = mkproject(
            owner=self.user, name='acme', github_repo='o/acme', execution_mode='cloud'
        )
        give_anthropic(self.project, validated=True)
        give_github(self.project, validated=True)
        Workspace.objects.filter(pk=self.project.workspace_id).update(runs_on='box')
        self.host = attach_box(
            self.project,
            name='box-a',
            work_kinds=['setup', 'tickets', 'rulebook_scan'],
            max_concurrent=2,
            observed_at=timezone.now(),
            disk_free_gb=60,
        )

    def _box(self, name):
        host, host.bearer = mint_host(
            self.project.workspace, name=name, work_kinds=['setup', 'tickets', 'rulebook_scan']
        )
        return host

    def _ticket(self, project=None, **kw):
        kw.setdefault('status', 'queued')
        return DevToolsTicket.objects.create(
            id=f'D-{next(_ids):04d}',
            type='fix',
            prerequisites=kw.pop('prerequisites', []),
            what_to_do='do',
            acceptance_criteria=[],
            notes='',
            owner=self.user,
            project=project or self.project,
            **kw,
        )

    def _claim(self, host=None, protocol=2, kinds=KINDS):
        host = host or self.host
        return self.client.get(
            f'/api/devtools/host/next-work/?kinds={kinds}&protocol={protocol}',
            HTTP_AUTHORIZATION=f'Bearer {host.bearer}',
        )


class TestTicketDemand(DemandTestCase):
    def test_a_queued_ticket_is_claimed_by_its_own_box_and_not_another(self):
        self._ticket()
        other = self._box('box-b')

        self.assertEqual(self._claim(host=other).status_code, 204)
        resp = self._claim()

        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual((body['kind'], body['project_id']), ('tickets', self.project.id))
        self.assertEqual(body['lanes'], ['tickets'])
        self.assertTrue(body['exit_when_idle'])
        self.assertEqual(body['max_concurrency'], 2)
        self.assertEqual(body['host_protocol'], 2)
        work = HostWork.objects.get(pk=body['work_id'])
        self.assertEqual((work.state, work.host_id), (HostWork.State.RUNNING, self.host.id))

    def test_nothing_is_derived_with_the_flag_off_a_fleet_workspace_or_protocol_1(self):
        self._ticket()
        with self.subTest('protocol 1'):
            self.assertEqual(self._claim(protocol=1).status_code, 204)
        with self.subTest('flag off'), override_settings(VARIC_BOX_EXECUTION=False):
            self.assertEqual(self._claim().status_code, 204)
        with self.subTest('fleet workspace'):
            Workspace.objects.filter(pk=self.project.workspace_id).update(runs_on='fleet')
            self.assertEqual(self._claim().status_code, 204)
        self.assertFalse(HostWork.objects.exists())

    def test_a_ticket_blocked_on_a_prerequisite_derives_nothing(self):
        first = self._ticket(status='ready')
        self._ticket(prerequisites=[first.id])

        self.assertEqual(self._claim().status_code, 204)

    def test_an_idle_exit_does_not_respawn_until_a_new_ticket_is_queued(self):
        self._ticket()
        work_id = self._claim().json()['work_id']
        # The runner found nothing it could take and left.
        self.client.post(
            f'/api/devtools/host/work/{work_id}/result/',
            data={'ok': True, 'idle': True, 'exit_code': 0},
            content_type='application/json',
            HTTP_AUTHORIZATION=f'Bearer {self.host.bearer}',
        )
        self.assertEqual(HostWork.objects.get(pk=work_id).state, HostWork.State.DONE)
        # Past the cooldown: still nothing queued since it left, so no runner.
        now = timezone.now()
        DevToolsTicket.objects.update(updated_at=now - timedelta(minutes=10))
        HostWork.objects.filter(pk=work_id).update(ended_at=now - timedelta(minutes=5))
        self.assertEqual(self._claim().status_code, 204)

        self._ticket()
        self.assertEqual(self._claim().status_code, 200)

    def test_two_claims_for_one_project_give_one_unit(self):
        self._ticket()
        self._ticket()
        self.assertEqual(self._claim().status_code, 200)
        self.assertEqual(self._claim().status_code, 204)
        self.assertEqual(HostWork.objects.filter(kind='tickets').count(), 1)

    def test_derive_refuses_a_project_on_another_box(self):
        self._ticket()
        self.assertIsNone(host_demand.derive(self._box('box-b'), ['tickets'], 2))


class TestRunnerToken(DemandTestCase):
    def setUp(self):
        super().setUp()
        self._ticket()
        self.work_id = self._claim().json()['work_id']
        self.path = f'/api/devtools/host/work/{self.work_id}/runner-token/'

    def test_the_held_unit_gets_the_token_the_runner_claim_accepts(self):
        resp = self.client.get(self.path, HTTP_AUTHORIZATION=f'Bearer {self.host.bearer}')

        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp['Cache-Control'], 'no-store')
        token = resp.json()['runner_token']
        self.assertEqual(resp.json()['project_id'], self.project.id)
        claim = self.client.get(
            '/api/devtools/runner/next-job-v2/', HTTP_AUTHORIZATION=f'Bearer {token}'
        )
        self.assertEqual(claim.status_code, 200)

    def test_the_runner_commits_as_the_person_whose_github_pushes_it(self):
        """A box has no git identity and its agent made one up (`agent@varic.dev`, e2e #4). The
        commit is the person's, as on their Mac: the owner of the GitHub connection that pushes."""
        pusher = User.objects.create(
            username='ada', email='ada@example.com', first_name='Ada', last_name='Lovelace'
        )

        project_connections(self.project).filter(integration='github').update(owner=pusher)
        got = self.client.get(self.path, HTTP_AUTHORIZATION=f'Bearer {self.host.bearer}').json()
        self.assertEqual((got['git_name'], got['git_email']), ('Ada Lovelace', 'ada@example.com'))

    def test_a_person_without_an_email_is_never_given_an_invented_one(self):
        User.objects.filter(pk=self.user.pk).update(email='')
        got = self.client.get(self.path, HTTP_AUTHORIZATION=f'Bearer {self.host.bearer}').json()
        self.assertEqual((got['git_name'], got['git_email']), ('', ''))

    def test_another_box_gets_409(self):
        other = self._box('box-b')
        resp = self.client.get(self.path, HTTP_AUTHORIZATION=f'Bearer {other.bearer}')
        self.assertEqual(resp.status_code, 409)

    def test_a_setup_unit_gets_409(self):
        HostWork.objects.filter(pk=self.work_id).update(state=HostWork.State.DONE)
        hw.enqueue(self.project)
        setup_id = self._claim(kinds='setup').json()['work_id']
        resp = self.client.get(
            f'/api/devtools/host/work/{setup_id}/runner-token/',
            HTTP_AUTHORIZATION=f'Bearer {self.host.bearer}',
        )
        self.assertEqual(resp.status_code, 409)


class TestScanDemand(DemandTestCase):
    """Mirrors `/runner/next-scan/`'s refusals (`test_rulebook_scan_claim.py`)."""

    def setUp(self):
        super().setUp()
        self.project.rulebook_enabled = True
        self.project.save(update_fields=['rulebook_enabled'])
        self.rulebook = ProjectRulebook.objects.create(project=self.project, scan_state='pending')

    def _scan(self):
        return self._claim(kinds='rulebook_scan')

    def test_a_pending_scan_is_derived_with_the_scan_lane(self):
        resp = self._scan()
        self.assertEqual(resp.status_code, 200)
        self.assertEqual((resp.json()['kind'], resp.json()['lanes']), ('rulebook_scan', ['scan']))

    def test_a_scan_already_running_is_not_derived(self):
        ProjectRulebook.objects.filter(pk=self.rulebook.pk).update(scan_state='scanning')
        self.assertEqual(self._scan().status_code, 204)

    def test_rulebook_off_is_not_derived(self):
        Project.objects.filter(pk=self.project.pk).update(rulebook_enabled=False)
        self.assertEqual(self._scan().status_code, 204)

    def test_a_local_project_is_not_derived(self):
        Project.objects.filter(pk=self.project.pk).update(execution_mode='local')
        self.assertEqual(self._scan().status_code, 204)

    def test_no_rulebook_is_not_derived(self):
        self.rulebook.delete()
        self.assertEqual(self._scan().status_code, 204)

    def test_invalid_credentials_are_not_derived(self):
        from credentials_core import GITHUB

        project_connections(self.project).filter(integration=GITHUB).delete()
        self.assertEqual(self._scan().status_code, 204)
