"""The setup checklist tells the truth about a cloud project, step by step (R429).

Four steps -- credentials, box, rulebook, setup -- each with a state and a sentence the server
writes, so the rail's ring and the panel say the same thing the rest of the product does. It
is polled, so an unchanged answer is a 304.

Run: infra/scripts/backend_tests.sh devtools.tests.test_readiness
"""

from datetime import timedelta
from types import SimpleNamespace
from unittest import mock

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.utils import timezone

from .. import box_rpc, host_work, readiness, setup_store
from ..factories import attach_box, mkproject, workspace_for
from ..models import (
    BoxInstallToken,
    HostWork,
    Project,
    ProjectRulebook,
    ProjectSetupRecipe,
    WorkerHost,
    Workspace,
)
from . import test_box_rpc as rpc
from .test_setup_cloud import _cage_off, _cage_on


def _creds(ok=True, github=True):
    """`_credentials_valid` and the status projection behind it, without a validator call."""
    status = SimpleNamespace(github_valid=github, anthropic_valid=ok)
    return mock.patch.multiple(
        'devtools.api',
        _credentials_valid=mock.MagicMock(return_value=ok and github),
        _credential_status_out=mock.MagicMock(return_value=status),
    )


class ReadinessTest(TestCase):
    def setUp(self):
        self.user = User.objects.create(username='owner')
        self.ws = workspace_for(self.user)
        self.project = mkproject(name='acme/web', owner=self.user, github_repo='acme/web')
        ProjectRulebook.objects.create(project=self.project)
        self.client.force_login(self.user)
        box_rpc._client = rpc.FakeRedis()
        self.addCleanup(setattr, box_rpc, '_client', None)

    def _get(self, creds=True, **headers):
        with _creds(creds), _cage_on():
            return self.client.get(
                f'/api/devtools/projects/{self.project.id}/readiness/', **headers
            )

    def _body(self, creds=True):
        res = self._get(creds)
        self.assertEqual(res.status_code, 200, res.content)
        return res.json()

    def _step(self, body, key):
        return next(s for s in body['steps'] if s['key'] == key)

    def _box(self, seen_ago=timedelta(seconds=5), live=True, **kw):
        kw.setdefault('name', 'build-01')
        kw.setdefault('os', 'Ubuntu 24.04')
        host = attach_box(self.project, **kw)
        WorkerHost.objects.filter(pk=host.pk).update(
            last_seen_at=timezone.now() - seen_ago if seen_ago is not None else None
        )
        # A connected box holds its channel too: chat's code reads need it, so readiness does.
        if live:
            box_rpc._client.set(box_rpc.LIVE.format(host.id), 'conn', ex=45)
        return host

    # -- the four steps ----------------------------------------------------------------

    def test_a_fresh_project_with_a_box_nobody_has_connected(self):
        host = WorkerHost.objects.create(workspace=self.ws, name='box-1')
        Project.objects.filter(pk=self.project.pk).update(box=host)
        body = self._body()
        self.assertEqual(
            [s['key'] for s in body['steps']], ['credentials', 'box', 'rulebook', 'setup']
        )
        self.assertEqual(self._step(body, 'credentials')['state'], 'done')
        self.assertEqual(
            self._step(body, 'credentials')['detail'], 'GitHub and Anthropic connected'
        )
        box = self._step(body, 'box')
        self.assertEqual(
            (box['state'], box['title'], box['detail'], box['reason'], box['action']),
            ('waiting', 'Connect a worker', '', '', None),
        )
        rb = self._step(body, 'rulebook')
        self.assertEqual(rb['state'], 'queued')
        self.assertEqual(rb['detail'], 'Starts automatically once your worker connects.')
        setup = self._step(body, 'setup')
        self.assertEqual(
            (setup['state'], setup['title'], setup['detail'], setup['reason'], setup['action']),
            (
                'blocked',
                'How to run your app',
                'Needs your worker first',
                'varic works out how to install and start your app, so it can test its own changes.',
                'queue_setup',
            ),
        )
        self.assertEqual((body['done_count'], body['total'], body['complete']), (1, 4, False))
        self.assertEqual(body['workspace_id'], self.ws.id)

    def test_missing_credentials_are_named(self):
        body = self._body(creds=False)
        cred = self._step(body, 'credentials')
        self.assertEqual(cred['state'], 'todo')
        self.assertIn('Anthropic', cred['detail'])  # its AI is Claude: that is the key it needs

    def test_an_online_box_is_done_and_setup_can_start(self):
        self._box()
        body = self._body()
        box = self._step(body, 'box')
        self.assertEqual(
            (box['state'], box['detail']), ('done', 'build-01 · Ubuntu 24.04 · online')
        )
        self.assertEqual(body['box']['name'], 'build-01')
        self.assertTrue(body['box']['online'])
        setup = self._step(body, 'setup')
        self.assertEqual(setup['state'], 'todo')
        self.assertEqual(setup['title'], 'Set up how to run this project')
        self.assertEqual(setup['detail'], 'About 5–15 minutes on build-01')
        self.assertEqual(setup['action'], 'start_setup')

    def test_an_offline_box_says_when_it_was_last_seen_and_work_waits(self):
        self._box(seen_ago=timedelta(minutes=20), live=False)
        body = self._body()
        box = self._step(body, 'box')
        self.assertEqual(box['state'], 'offline')
        self.assertEqual(box['title'], 'Worker offline')
        self.assertEqual(box['detail'], 'build-01 · last seen 20 min ago')
        self.assertIn('starts the moment build-01 reconnects', box['reason'])
        Workspace.objects.filter(pk=self.ws.pk).update(runs_on='box')
        with override_settings(VARIC_BOX_EXECUTION=True):  # a box that is handed scans
            back = self._step(self._body(), 'rulebook')['detail']
        self.assertEqual(back, 'Queued. Starts when build-01 is back.')
        self.assertFalse(body['box']['online'])
        # An offline box is still a box: it counts, but the project is not "all set".
        self.assertEqual(body['done_count'], 2)
        self.assertFalse(body['complete'])

    def test_rulebook_states(self):
        self._box()
        rb = ProjectRulebook.objects.get(project=self.project)
        rb.scan_state = 'scanning'
        rb.save()
        step = self._step(self._body(), 'rulebook')
        self.assertEqual(
            (step['state'], step['title'], step['detail']),
            (
                'running',
                'Learning this repo’s conventions…',
                'Usually 3–8 minutes. You can leave this page.',
            ),
        )
        rb.scan_state = 'failed'
        rb.save()
        with _creds(True, github=False), _cage_on():
            step = self._step(
                self.client.get(f'/api/devtools/projects/{self.project.id}/readiness/').json(),
                'rulebook',
            )
        self.assertEqual(
            (step['state'], step['title'], step['detail'], step['action']),
            (
                'failed',
                'Rulebook didn’t finish',
                'Couldn’t read acme/web — check GitHub access',
                'retry_rulebook',
            ),
        )
        rb.scan_state = 'ready'
        # A rule is a `###` heading (the scan's export); bullets are its body, and the
        # open questions at the end are not rules.
        rb.system_md = (
            '## stack\n\n### runtime\n- `npm run dev`\n- `npm run build`\n\n'
            '### language\nPlain JS.\n\n## tests\n\n### no-tests\nNone.\n\n'
            '## Open questions\n- Add a linter?\n'
        )
        rb.user_md = '### keep-prs-small\nOne change per PR.\n'
        rb.save()
        step = self._step(self._body(), 'rulebook')
        self.assertEqual((step['state'], step['detail']), ('done', 'Ready · 4 rules'))

    def test_setup_queued_while_the_box_is_away(self):
        self._box(seen_ago=timedelta(minutes=30), live=False)
        host_work.enqueue_once(self.project)
        step = self._step(self._body(), 'setup')
        self.assertEqual(
            (step['state'], step['detail']), ('queued', 'Queued. Starts when build-01 is back.')
        )

    def test_a_project_with_no_box_at_all_waits_for_one(self):
        body = self._body()
        box = self._step(body, 'box')
        self.assertEqual(
            (box['state'], box['title'], box['detail']), ('waiting', 'Connect a worker', '')
        )
        self.assertEqual(
            self._step(body, 'rulebook')['detail'],
            'Starts automatically once your worker connects.',
        )

    def test_a_pressed_setup_the_box_has_not_claimed_is_queued_not_running(self):
        # The press claims the project's run slot at once; the unit waits for the box.
        self._box(seen_ago=timedelta(minutes=30), live=False)
        setup_store.claim(self.project)
        host_work.enqueue_once(self.project)
        step = self._step(self._body(), 'setup')
        self.assertEqual(
            (step['state'], step['detail']), ('queued', 'Queued. Starts when build-01 is back.')
        )

    def test_a_pressed_setup_on_an_online_box_reads_as_starting(self):
        # The online box claims it on its next poll: the mock's running state, never "Queued".
        self._box()
        setup_store.claim(self.project)
        host_work.enqueue_once(self.project)
        step = self._step(self._body(), 'setup')
        self.assertEqual(
            (step['state'], step['title'], step['detail']),
            ('running', 'Working out how to run this project…', 'Cloning acme/web · just started'),
        )
        # "1 min so far" the second Start was pressed read as a run already underway (e2e #4).
        HostWork.objects.filter(project=self.project, kind='setup').update(
            created_at=timezone.now() - timedelta(minutes=3)
        )
        self.assertEqual(
            self._step(self._body(), 'setup')['detail'], 'Cloning acme/web · 3 min so far'
        )

    @override_settings(VARIC_BOX_EXECUTION=True)
    def test_a_pending_rulebook_reads_as_learning_only_on_a_box_that_runs_scans(self):
        # Prod, 2026-10-10: an online box that was handed no scans said "Learning…" for days.
        self._box()
        waiting = ('queued', 'Your worker is connected but isn’t ready to run scans yet.')
        step = self._step(self._body(), 'rulebook')  # the workspace is not on its box yet
        self.assertEqual((step['state'], step['detail']), waiting)
        Workspace.objects.filter(pk=self.ws.pk).update(runs_on='box')
        step = self._step(self._body(), 'rulebook')
        self.assertEqual(
            (step['state'], step['title']), ('running', 'Learning this repo’s conventions…')
        )
        with override_settings(VARIC_BOX_EXECUTION=False):  # boxes are handed nothing
            step = self._step(self._body(), 'rulebook')
        self.assertEqual((step['state'], step['detail']), waiting)

    def test_last_seen_reads_the_freshest_stamp(self):
        # last_seen_at is coarsened to five minutes; the box's own report is newer.
        host = self._box(seen_ago=timedelta(minutes=20), live=False)
        WorkerHost.objects.filter(pk=host.pk).update(
            observed_at=timezone.now() - timedelta(minutes=16)
        )
        body = self._body()
        self.assertEqual(self._step(body, 'box')['detail'], 'build-01 · last seen 16 min ago')

    def test_a_box_that_just_enrolled_is_connecting_not_offline(self):
        host = self._box(live=False)
        BoxInstallToken.objects.create(
            workspace=self.ws, host=host, token_hash='h1', prefix='p', used_at=timezone.now()
        )
        body = self._body()
        box = self._step(body, 'box')
        self.assertEqual((box['state'], box['detail']), ('waiting', 'Waiting for your worker…'))
        self.assertTrue(body['box']['connecting'])
        self.assertEqual(
            self._step(body, 'rulebook')['detail'], 'Queued. Starts when build-01 connects.'
        )
        self.assertFalse(body['box']['online'])

    def _failed_setup(self, *, reason, blocked=False, frames=(), error_kind='refused'):
        host = self._box()
        work = host_work.enqueue_once(self.project)
        HostWork.objects.filter(pk=work.pk).update(
            state='failed', host=host, error_kind=error_kind, reason=reason, frames=list(frames)
        )
        setup_store.release(self.project, state='failed', reason=reason, blocked=blocked)
        return self._step(self._body(), 'setup')

    def test_a_failed_setup_names_the_runs_own_reason_once(self):
        wait = {'event': 'end_check_waiting', 'budget_s': 60, 'elapsed_s': 54}
        step = self._failed_setup(
            reason='varic only records a setup it has seen work. This one did not finish.',
            frames=[{'event': 'planned', 'steps': 5}, wait, {'event': 'thinking'}],
        )
        self.assertEqual(
            (step['state'], step['title'], step['detail'], step['reason'], step['action']),
            (
                'failed',
                'Setup didn’t finish',
                'The app didn’t come up within 60s.',
                '',
                'retry_setup',
            ),
        )

    def test_a_short_failure_reason_is_said_once(self):
        step = self._failed_setup(reason='npm install exited 1.', error_kind='agent_failed')
        self.assertEqual((step['detail'], step['reason']), ('npm install exited 1.', ''))

    def test_a_lost_box_keeps_its_own_reason_over_the_frames(self):
        wait = {'event': 'end_check_waiting', 'budget_s': 60, 'elapsed_s': 30}
        step = self._failed_setup(reason=host_work.HOST_LOST, frames=[wait], error_kind='host_lost')
        self.assertNotIn('60s', step['detail'] + step['reason'])

    def test_a_blocked_setup_is_not_called_a_network_problem_and_can_retry(self):
        why = (
            'vite.config.js has server.open: true which crashes the dev server in '
            'non-desktop environments (tries to spawn xdg-open that does not exist). '
            'The project cannot run without changing it.'
        )
        step = self._failed_setup(reason=why, blocked=True, error_kind='blocked')
        self.assertEqual(step['state'], 'blocked')
        self.assertEqual(step['detail'], 'Needs a change only you can make')
        self.assertEqual(step['reason'], why)
        self.assertEqual(step['action'], 'retry_setup')
        self.assertNotIn('reach', step['title'] + step['detail'])

    def test_a_box_fault_is_said_as_varics_problem_never_as_the_persons(self):
        """Real box 2026-09-27: an empty bind mount read as "Needs a change only you can make"."""
        why = (
            'Setup could not run on this box: the container sees an empty project folder. This '
            'is a problem with the box or varic, not with your project.'
        )
        step = self._failed_setup(reason=why, error_kind='box_fault')
        self.assertEqual(
            (step['state'], step['detail'], step['reason'], step['action']),
            ('failed', readiness.BOX_FAULT, why, 'retry_setup'),
        )
        self.assertNotIn('only you', step['detail'])

    def test_setup_running_names_its_phase_and_elapsed_minutes(self):
        host = self._box()
        work = host_work.enqueue_once(self.project)
        HostWork.objects.filter(pk=work.pk).update(
            state='running',
            host=host,
            phase='cloning',
            claimed_at=timezone.now() - timedelta(minutes=3),
        )
        step = self._step(self._body(), 'setup')
        self.assertEqual(step['state'], 'running')
        self.assertEqual(step['title'], 'Working out how to run this project…')
        self.assertEqual(step['detail'], 'Cloning acme/web · 3 min so far')

    def test_a_resting_conversation_waits_for_an_answer_only_while_a_question_is_open(self):
        """A box on an older release reports `waiting_for_you` after a turn that asked
        nothing; the checklist said "Waiting for your answer" over no question (2026-09-28)."""
        host = self._box()
        work = host_work.enqueue_once(self.project)
        HostWork.objects.filter(pk=work.pk).update(
            state='running', host=host, phase='waiting_for_you'
        )
        ask = {'id': 'ask-1', 'kind': 'question', 'question': 'Port?'}
        waiting = {'kind': 'state', 'state': 'waiting_for_you'}
        row = ProjectSetupRecipe.objects.create(project=self.project, runbook='npm i && npm start')
        row.run_detail = {'transcript': [{'kind': 'you', 'text': 'go'}, waiting]}
        row.save(update_fields=['run_detail'])
        self.assertEqual(self._step(self._body(), 'setup')['state'], 'done')
        row.run_detail = {'transcript': [{'kind': 'ask', 'ask': ask}, waiting]}
        row.save(update_fields=['run_detail'])
        self.assertEqual(self._step(self._body(), 'setup')['title'], 'Waiting for your answer')

    def test_a_blocked_turn_with_the_session_open_is_never_a_spinner(self):
        """The turn ended on a blocked verdict and the box keeps the conversation open: the
        checklist spun "Working out how to run this project…" over it (2026-09-28)."""
        host = self._box()
        work = host_work.enqueue_once(self.project)
        HostWork.objects.filter(pk=work.pk).update(state='running', host=host, phase='done')
        verdict = {
            'kind': 'verdict',
            'verified': False,
            'partial': False,
            'blocked_by': 'Code error: SignedIn is not exported',
            'why_not_recorded': '',
            'app_url': '',
        }
        row = ProjectSetupRecipe.objects.create(project=self.project)
        row.run_detail = {'transcript': [verdict, {'kind': 'state', 'state': 'done'}]}
        row.save(update_fields=['run_detail'])
        step = self._step(self._body(), 'setup')
        self.assertEqual(
            (step['state'], step['title'], step['reason']),
            ('blocked', 'Blocked — needs you', verdict['blocked_by']),
        )
        row.run_detail = {
            'transcript': [{**verdict, 'blocked_by': ''}, {'kind': 'state', 'state': 'done'}]
        }
        row.save(update_fields=['run_detail'])
        self.assertEqual(self._step(self._body(), 'setup')['state'], 'waiting')

    def test_a_turn_over_with_nothing_saved_never_reads_done(self):
        """Real box, 2026-10-03: the agent asked in prose, nothing was saved, and the checklist
        said "Done -- Ask for changes on How to run" over a setup that never finished."""
        host = self._box()
        work = host_work.enqueue_once(self.project)
        HostWork.objects.filter(pk=work.pk).update(state='running', host=host, phase='done')
        row = ProjectSetupRecipe.objects.create(project=self.project)
        row.run_detail = {
            'transcript': [
                {'kind': 'said', 'text': 'Should I add a web server, or something else?'},
                {'kind': 'state', 'state': 'done'},
            ]
        }
        row.save(update_fields=['run_detail'])
        step = self._step(self._body(), 'setup')
        self.assertEqual(step['state'], 'waiting')
        self.assertNotEqual(step['title'], 'Done')
        self.assertIn('needs you', step['title'])
        self.assertIn('Nothing is saved', step['detail'])

    def test_setup_done_once_a_runbook_is_recorded(self):
        self._box()
        ProjectSetupRecipe.objects.create(project=self.project, runbook='npm i && npm start')
        step = self._step(self._body(), 'setup')
        self.assertEqual(
            (step['state'], step['detail']), ('done', 'varic can run and check this project')
        )

    def test_setup_blocked_when_the_deployment_has_no_sandbox(self):
        self._box()
        with _creds(), _cage_off():
            body = self.client.get(f'/api/devtools/projects/{self.project.id}/readiness/').json()
        step = self._step(body, 'setup')
        self.assertEqual(
            (step['state'], step['reason'], step['action']), ('blocked', setup_store.CAGE_OFF, None)
        )

    def test_everything_done_is_complete_and_polls_slowly(self):
        self._box()
        ProjectRulebook.objects.filter(project=self.project).update(scan_state='ready')
        ProjectSetupRecipe.objects.create(project=self.project, runbook='x')
        body = self._body()
        self.assertEqual((body['done_count'], body['complete'], body['poll_s']), (4, True, 30))

    def test_work_in_flight_polls_fast(self):
        self._box()
        ProjectRulebook.objects.filter(project=self.project).update(scan_state='scanning')
        self.assertEqual(self._body()['poll_s'], 5)

    # -- the wire ----------------------------------------------------------------------

    def test_an_unchanged_answer_is_a_304(self):
        self._box()
        first = self._get()
        self.assertEqual(first['Cache-Control'], 'no-cache')
        etag = first['ETag']
        again = self._get(HTTP_IF_NONE_MATCH=etag)
        self.assertEqual(again.status_code, 304)
        ProjectRulebook.objects.filter(project=self.project).update(scan_state='ready')
        changed = self._get(HTTP_IF_NONE_MATCH=etag)
        self.assertEqual(changed.status_code, 200)
        self.assertNotEqual(changed['ETag'], etag)

    def test_another_workspaces_project_is_a_404(self):
        stranger = User.objects.create(username='stranger')
        self.client.force_login(stranger)
        self.assertEqual(self._get().status_code, 404)

    def test_a_local_project_has_no_checklist(self):
        Project.objects.filter(pk=self.project.pk).update(execution_mode='local')
        res = self._get()
        self.assertEqual(res.status_code, 409)
        self.assertEqual(res.json()['code'], 'local_project')

    # -- cancelling a queued setup -----------------------------------------------------

    def test_cancel_removes_the_queued_setup(self):
        host_work.enqueue_once(self.project)
        res = self.client.delete(f'/api/devtools/projects/{self.project.id}/setup/queued/')
        self.assertEqual(res.status_code, 200, res.content)
        self.assertFalse(HostWork.objects.filter(project=self.project).exists())

    def test_cancel_leaves_a_running_setup_alone(self):
        host = self._box()
        work = host_work.enqueue_once(self.project)
        HostWork.objects.filter(pk=work.pk).update(state='running', host=host)
        res = self.client.delete(f'/api/devtools/projects/{self.project.id}/setup/queued/')
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()['cancelled'], False)
        self.assertTrue(HostWork.objects.filter(pk=work.pk, state='running').exists())

    def test_cancel_on_another_workspaces_project_is_a_404(self):
        host_work.enqueue_once(self.project)
        self.client.force_login(User.objects.create(username='stranger'))
        res = self.client.delete(f'/api/devtools/projects/{self.project.id}/setup/queued/')
        self.assertEqual(res.status_code, 404)
        self.assertTrue(HostWork.objects.filter(project=self.project).exists())
