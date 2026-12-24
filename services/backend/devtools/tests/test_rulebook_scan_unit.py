"""The rulebook scan is a unit of worker work.

  * a waiting rulebook gets one unit; a worker that takes scans claims it and the rulebook
    reads `scanning`; the unit says which model, which login and which code;
  * the unit waits, by name, while the rulebook is off, no model is chosen, or GitHub or the
    model's credential is missing -- and is claimed as soon as that is fixed;
  * the answer writes the scanned layer and nothing else; a failed scan keeps what was there;
  * a scan whose worker vanished goes back on the queue, five times at most;
  * a scan takes no `max_concurrent` slot, and a worker runs one at a time.

Run:
    SQLITE_LANE_ALL=1 infra/scripts/backend_tests_sqlite.sh devtools.tests.test_rulebook_scan_unit
"""

from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase, tag
from django.utils import timezone

from credentials_core import GITHUB

from .. import host_work, rulebook_scan, rules_file
from ..api.core_harness import NO_MODEL
from ..factories import attach_box, give_anthropic, give_github, mkproject, project_connections
from ..host_work_kinds import BOX_LOST
from ..models import HostWork, Project, ProjectRulebook
from ..tasks.host_work import reclaim_stale_work

SCAN = HostWork.Kind.RULEBOOK_SCAN
FOUND = '## Tests\n- Keep tests in tests/.'


class _Scan(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('scan_u', 'scan@t.com', 'pw')
        self.client.force_login(self.user)
        self.project = mkproject(
            name='acme', github_repo='o/acme', owner=self.user, rulebook_enabled=True
        )
        give_anthropic(self.project, validated=True)
        give_github(self.project, validated=True)
        self.host = attach_box(
            self.project,
            work_kinds=['setup', 'rulebook_scan'],
            observed_at=timezone.now(),
            last_seen_at=timezone.now(),
            disk_free_gb=60,
        )
        self.rb = ProjectRulebook.objects.create(project=self.project, scan_state='pending')

    def as_box(self, method, path, host=None, **kw):
        bearer = (host or self.host).bearer
        call = getattr(self.client, method)
        return call(
            f'/api/devtools/host/{path}',
            HTTP_AUTHORIZATION=f'Bearer {bearer}',
            content_type='application/json',
            **kw,
        )

    def claim(self, kinds='setup,rulebook_scan'):
        return self.as_box('get', f'next-work/?kinds={kinds}')

    def unit(self):
        return HostWork.objects.filter(project=self.project, kind=SCAN).order_by('-id').first()

    def held(self) -> int:
        rulebook_scan.queue(self.project)
        res = self.claim()
        self.assertEqual(res.status_code, 200, res.content)
        return res.json()['work_id']

    def answer(self, work_id, **payload):
        return self.as_box('post', f'work/{work_id}/result/', data=payload)

    def state(self):
        self.rb.refresh_from_db()
        return self.rb.scan_state


class QueueAndClaim(_Scan):
    def test_a_waiting_rulebook_gets_one_unit_and_its_worker_claims_it(self):
        first = rulebook_scan.queue(self.project)
        self.assertEqual(rulebook_scan.queue(self.project).id, first.id)
        self.assertEqual(self.state(), 'pending')

        res = self.claim()

        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual((res.json()['kind'], res.json()['work_id']), (SCAN, first.id))
        self.assertEqual(self.state(), 'scanning')
        self.assertEqual(self.claim().status_code, 204)

    def test_nothing_is_queued_for_a_rulebook_that_is_not_waiting_or_is_off(self):
        ProjectRulebook.objects.filter(pk=self.rb.pk).update(scan_state='ready')
        self.assertIsNone(rulebook_scan.queue(self.project))
        ProjectRulebook.objects.filter(pk=self.rb.pk).update(scan_state='pending')
        self.project.rulebook_enabled = False
        self.assertIsNone(rulebook_scan.queue(self.project))
        self.assertFalse(HostWork.objects.exists())

    def test_a_worker_that_takes_no_scans_is_not_handed_one(self):
        rulebook_scan.queue(self.project)
        self.assertEqual(self.claim(kinds='setup').status_code, 204)
        self.assertEqual(self.state(), 'pending')

    def test_the_unit_names_the_model_the_login_and_the_code(self):
        res = self.as_box('get', f'work/{self.held()}/scan/')

        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res['Cache-Control'], 'no-store')
        spec = res.json()
        self.assertEqual(spec['project_id'], self.project.id)
        self.assertEqual(spec['agent']['model'], rulebook_scan._auditor(self.project)[0])
        self.assertTrue(spec['agent']['model'])
        self.assertEqual(spec['login']['provider'], 'anthropic')
        self.assertEqual((spec['github_repo'], spec['folder']), ('o/acme', ''))
        self.assertTrue(spec['github_token'])

    def test_only_a_held_scan_unit_is_told_what_to_scan(self):
        work_id = self.held()
        other = attach_box(mkproject(name='other', owner=self.user), name='box-other')
        self.assertEqual(self.as_box('get', f'work/{work_id}/scan/', host=other).status_code, 409)
        setup = host_work.enqueue(self.project)
        self.assertEqual(self.claim(kinds='setup').json()['work_id'], setup.id)
        self.assertEqual(self.as_box('get', f'work/{setup.id}/scan/').status_code, 409)

    def test_a_scan_takes_no_slot_and_a_worker_runs_one_at_a_time(self):
        setup = host_work.enqueue(self.project)
        self.assertEqual(self.claim(kinds='setup').json()['work_id'], setup.id)
        self.assertEqual(self.host.max_concurrent, 1)
        self.held()  # claimed beside the setup that fills the worker's one slot

        second = mkproject(name='second', github_repo='o/second', owner=self.user)
        second.rulebook_enabled = True
        second.save(update_fields=['rulebook_enabled'])
        Project.objects.filter(pk=second.pk).update(box=self.host)
        give_anthropic(second, validated=True)
        give_github(second, validated=True)
        ProjectRulebook.objects.create(project=second, scan_state='pending')
        rulebook_scan.queue(Project.objects.get(pk=second.pk))
        self.assertEqual(self.claim().status_code, 204)


class Waiting(_Scan):
    def waits_for(self) -> str:
        rulebook_scan.queue(self.project)
        self.assertEqual(self.claim().status_code, 204)
        unit = self.unit()
        self.assertEqual((unit.state, unit.error_kind), (HostWork.State.QUEUED, 'no_credential'))
        self.assertEqual(self.state(), 'pending')
        return unit.reason

    def test_without_github_it_waits_and_runs_once_github_is_back(self):
        project_connections(self.project).filter(integration=GITHUB).delete()
        self.assertEqual(self.waits_for(), rulebook_scan.NEEDS_GITHUB)
        give_github(self.project, validated=True)
        self.assertEqual(self.claim().status_code, 200)

    def test_without_the_models_credential_it_waits(self):
        from credentials_core import ANTHROPIC

        project_connections(self.project).filter(integration=ANTHROPIC).delete()
        self.assertEqual(self.waits_for(), rulebook_scan.NEEDS_MODEL)

    def test_with_no_model_chosen_it_never_runs_and_says_so(self):
        Project.objects.filter(pk=self.project.pk).update(harness=None)
        self.assertEqual(self.waits_for(), NO_MODEL)
        self.assertEqual(self.claim().status_code, 204)

    def test_turned_off_after_it_was_queued_it_waits(self):
        rulebook_scan.queue(self.project)
        Project.objects.filter(pk=self.project.pk).update(rulebook_enabled=False)
        self.assertEqual(self.waits_for(), rulebook_scan.TURNED_OFF)


class Answer(_Scan):
    def test_a_finished_scan_replaces_the_rules_file(self):
        rules_file.write(self.project.id, '- Mine')
        work_id = self.held()

        res = self.answer(work_id, ok=True, commit='abc123', detail={'rules': FOUND})

        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(self.state(), 'ready')
        self.assertEqual(rules_file.read(self.project.id), FOUND + '\n')
        self.assertEqual(self.rb.last_scan_commit, 'abc123')
        self.assertEqual(self.unit().state, HostWork.State.DONE)

    def test_a_scan_over_the_limit_fails_and_keeps_the_file(self):
        rules_file.write(self.project.id, '- Mine')
        self.answer(self.held(), ok=True, detail={'rules': '- x\n' * 2000})
        self.assertEqual(self.state(), 'failed')
        self.assertIn('too many rules', self.rb.scan_error)
        self.assertEqual(rules_file.read(self.project.id), '- Mine\n')

    def test_a_failed_scan_keeps_what_was_there_and_says_why(self):
        rules_file.write(self.project.id, '- kept')
        work_id = self.held()

        res = self.answer(work_id, ok=False, error='could not parse', error_kind='scan_failed')

        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(self.state(), 'failed')
        self.assertEqual(
            (rules_file.read(self.project.id), self.rb.scan_error), ('- kept\n', 'could not parse')
        )
        self.assertEqual(self.unit().state, HostWork.State.FAILED)

    def test_an_answer_with_no_rules_is_a_failure(self):
        self.answer(self.held(), ok=True, detail={'rules': '  '})
        self.assertEqual((self.state(), self.rb.scan_error), ('failed', rulebook_scan.NO_OUTPUT))

    def test_a_worker_that_lost_the_unit_cannot_answer_it(self):
        work_id = self.held()
        HostWork.objects.filter(pk=work_id).update(lease_expires_at=timezone.now())
        reclaim_stale_work()
        res = self.answer(work_id, ok=True, detail={'rules': FOUND})
        self.assertEqual(res.status_code, 409)
        self.assertEqual(self.state(), 'pending')


class Lost(_Scan):
    def lose(self, work_id):
        HostWork.objects.filter(pk=work_id).update(
            lease_expires_at=timezone.now() - timedelta(minutes=1)
        )
        reclaim_stale_work()

    def test_a_scan_whose_worker_vanished_goes_back_on_the_queue(self):
        work_id = self.held()
        self.lose(work_id)

        lost = HostWork.objects.get(pk=work_id)
        self.assertEqual((lost.state, lost.error_kind), (HostWork.State.FAILED, 'host_lost'))
        again = self.unit()
        self.assertEqual((again.state, again.attempt), (HostWork.State.QUEUED, 2))
        self.assertEqual(self.state(), 'pending')
        self.assertEqual(self.claim().json()['work_id'], again.id)

    def test_after_five_tries_it_fails_by_name(self):
        work_id = self.held()
        HostWork.objects.filter(pk=work_id).update(attempt=rulebook_scan.MAX_ATTEMPTS)
        self.lose(work_id)

        self.assertEqual((self.state(), self.rb.scan_error), ('failed', BOX_LOST))
        self.assertEqual(self.unit().id, work_id)

    def test_a_live_scan_is_left_alone(self):
        self.held()
        reclaim_stale_work()
        self.assertEqual(self.state(), 'scanning')


class Rescan(_Scan):
    def rescan(self):
        return self.client.post(f'/api/devtools/projects/{self.project.id}/rulebook/rescan/')

    def test_regenerate_queues_a_scan_from_ready_and_from_failed(self):
        for state in ('ready', 'failed'):
            with self.subTest(state=state):
                HostWork.objects.all().delete()
                ProjectRulebook.objects.filter(pk=self.rb.pk).update(scan_state=state)
                res = self.rescan()
                self.assertEqual(res.status_code, 200, res.content)
                self.assertEqual(res.json()['scan_state'], 'pending')
                self.assertEqual(self.unit().state, HostWork.State.QUEUED)

    def test_a_scan_already_queued_or_running_is_refused(self):
        rulebook_scan.queue(self.project)
        self.assertEqual(self.rescan().status_code, 409)
        self.claim()
        self.assertEqual(self.rescan().status_code, 409)

    def test_a_pending_rulebook_with_no_unit_can_be_queued_again(self):
        self.assertTrue(self.client.get(
            f'/api/devtools/projects/{self.project.id}/rulebook/'
        ).json()['pending_stale'])  # fmt: skip
        self.assertEqual(self.rescan().status_code, 200)
        self.assertIsNotNone(self.unit())

    def test_a_rulebook_that_is_off_says_so(self):
        ProjectRulebook.objects.filter(pk=self.rb.pk).update(scan_state='ready')
        Project.objects.filter(pk=self.project.pk).update(rulebook_enabled=False)
        res = self.rescan()
        self.assertEqual(res.status_code, 409)
        self.assertIn('turned off for this project', res.json()['detail'])


@tag('desktop')
class TurningItOn(_Scan):
    def test_turning_the_rulebook_on_queues_its_first_scan(self):
        self.rb.delete()
        Project.objects.filter(pk=self.project.pk).update(rulebook_enabled=False)
        res = self.client.patch(
            f'/api/devtools/projects/{self.project.id}/',
            data={'rulebook_enabled': True},
            content_type='application/json',
        )
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(ProjectRulebook.objects.get(project=self.project).scan_state, 'pending')
        self.assertEqual(self.unit().state, HostWork.State.QUEUED)

    def test_a_trigger_that_breaks_never_fails_the_write(self):
        self.rb.delete()
        Project.objects.filter(pk=self.project.pk).update(rulebook_enabled=False)
        with patch('devtools.rulebook_scan.queue', side_effect=RuntimeError('boom')):
            res = self.client.patch(
                f'/api/devtools/projects/{self.project.id}/',
                data={'rulebook_enabled': True},
                content_type='application/json',
            )
        self.assertEqual(res.status_code, 200, res.content)
