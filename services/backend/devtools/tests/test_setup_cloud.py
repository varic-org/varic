"""Cloud setup answers on the same five paths the desktop does, and refuses the same things.

The point of this module is PARITY OF PROMISE, not parity of implementation. A cloud capture is
a queued task and a desktop capture is a stream; that difference is allowed. What is not allowed
is for the cloud plane to record something the local plane would have refused, because then the
same product tells two different truths about whether a project works.

So every refusal here has a twin in `orchestrator/tests/test_setup_routes.py::RecordTest`, and
they are worth reading side by side.

Run: infra/scripts/backend_tests.sh devtools.tests.test_setup_cloud
"""

import contextlib
import json
import os
import sys
from unittest import mock

from django.contrib.auth.models import User
from django.test import Client, TestCase
from django.utils import timezone

from .. import setup_store
from ..factories import attach_box, vendor_model
from ..models import Project, ProjectSetupRecipe, Workspace, WorkspaceMembership

#: An end check, because a plan without one can never be recorded and most of these tests are
#: about something else.
_END = [{'kind': 'http_ok', 'url': 'http://localhost:3000/'}]


def _setup_cage():
    """The real module, reached the way the task reaches it."""
    services = os.path.dirname(
        os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    )
    if services not in sys.path:
        sys.path.insert(0, services)
    from setup_engine import cage as setup_cage

    return setup_cage


def _cage_on():
    return mock.patch.dict(os.environ, {_setup_cage().ENABLED_ENV: '1'})


def _cage_off():
    """Explicitly off. ABSENT means on (a self-hoster's default), so a test that wants the
    refusal has to say so the way varic.ai's `.env.prod` does."""
    return mock.patch.dict(os.environ, {_setup_cage().ENABLED_ENV: '0'})


def _github_ok():
    """A resolvable GitHub credential. The route checks it BEFORE claiming anything."""
    return mock.patch('devtools.credresolve.has_github', return_value=True)


@contextlib.contextmanager
def _beats_now():
    """Collapse the keepalive cadence so a test does not wait ten real seconds for a frame."""
    from .. import setup_follow

    with (
        mock.patch.object(setup_follow, 'BEAT_S', 0.0),
        mock.patch.object(setup_follow, 'POLL_S', 0.0),
    ):
        yield


def _box(side_effect):
    """Stand in for an OLDER BOX: the enqueue runs the effect inline, as a box claiming the
    unit and posting its result eventually does, and the unit ends the way the row did -- with
    no `frame` on the result, so the stream rebuilds its terminal frame from the row. The box
    that posts its own frame is `test_setup_box_interactive`'s."""

    def enqueue(project, **kw):
        from devtools import host_work

        work = host_work.HostWork.objects.create(
            project=project, kind='setup', state='running', params=kw.get('params') or {}
        )
        side_effect(project.id)
        row = ProjectSetupRecipe.objects.filter(project=project).first()
        if row is not None and row.run_state != 'running':
            host_work.finish(
                work,
                state='done' if row.run_state == 'done' else 'failed',
                reason=row.run_reason,
                result={'blocked': row.run_blocked},
            )
        return work

    return mock.patch('devtools.host_work.enqueue', side_effect=enqueue)


def _frames(response, limit=None):
    """The frames a client would parse: `data: ` lines and nothing else."""
    out = []
    for chunk in response.streaming_content:
        for line in chunk.decode().splitlines():
            if line.startswith('data: '):
                out.append(json.loads(line[6:]))
                if limit is not None and len(out) >= limit:
                    # Abandoned, never `response.close()`: that fires request_finished, which
                    # shuts the test's own database connection under every later test.
                    return out
    return out


def _body(**over):
    body = {
        'runbook': '# How to run acme\n\n1. `npm ci`\n',
        'verified': True,
        'plan': {
            'commands': [{'argv': ['npm', 'ci'], 'verdict': 'run', 'exit_code': 0}],
            'end_check': [{'kind': 'http_ok', 'url': 'http://localhost:3000/', 'contains': 'acme'}],
        },
    }
    body.update(over)
    return body


_BLOCKED_REASON = 'This project needs a DATABASE_URL before it can start.'


class CloudSetupTest(TestCase):
    def setUp(self):
        # Reach is purely a workspace question -- `access_q` has no owner clause, so a project
        # with no workspace is unreachable even by the person who made it.
        self.user = User.objects.create_user('owner', 'owner@example.com', 'pw')
        self.mate = User.objects.create_user('mate', 'mate@example.com', 'pw')
        self.workspace = Workspace.objects.create(name='w', slug='w', created_by=self.user)
        for user in (self.user, self.mate):
            WorkspaceMembership.objects.create(
                workspace=self.workspace, user=user, status=WorkspaceMembership.Status.ACTIVE
            )
        self.project = Project.objects.create(
            # Its branch confirmed: setup's first question is `test_setup_branch`'s.
            branch_from='user',
            branch_confirmed_at=timezone.now(),
            model=vendor_model('anthropic'),
            name='acme',
            owner=self.user,
            workspace=self.workspace,
            github_repo='acme/acme',
        )
        # A LIVE BOX. `/setup/capture/` refuses above the stream when nothing is listening
        # (`host_work.NO_HOST`), because a four-minute SSE watch over a queue with no worker
        # is the spinner-over-nothing this epic exists to end.
        attach_box(self.project, last_seen_at=timezone.now())
        self.client = Client()
        self.client.force_login(self.user)

    def _post(self, path, body=None):
        return self.client.post(
            f'/api/devtools/setup/{path}/?project_id={self.project.id}',
            data=body if body is not None else {},
            content_type='application/json',
        )

    def _status(self):
        return self.client.get(f'/api/devtools/setup/status/?project_id={self.project.id}')

    # -- what a project looks like before anything ------------------------------------------
    def test_a_project_with_no_setup_is_supported_and_empty(self):
        with _cage_on():
            out = self._status().json()
        self.assertTrue(out['supported'])
        self.assertEqual(out['runbook'], '')
        self.assertFalse(out['replayable'])

    def test_setup_turned_off_is_said_in_words_not_a_404(self):
        self.project.setup_enabled = False
        self.project.save(update_fields=['setup_enabled'])
        out = self._status().json()
        self.assertFalse(out['supported'])
        self.assertIn('turned off', out['reason'])

    # -- the refusals, twinned with the local plane -----------------------------------------
    def test_a_run_that_did_not_finish_cannot_be_recorded(self):
        """R370 on the other plane. 'Record anyway' must be unreachable here too."""
        res = self._post('record', _body(verified=False, partial=False))
        self.assertEqual(res.status_code, 400)
        self.assertIn('only records a setup it has seen work', res.json()['detail'])

    def test_a_run_with_nothing_defining_success_cannot_be_recorded(self):
        plan = {'commands': [{'argv': ['npm', 'ci']}], 'end_check': []}
        res = self._post('record', _body(plan=plan))
        self.assertEqual(res.status_code, 400)
        self.assertIn('nothing in it defines what working means', res.json()['detail'])

    def test_a_secret_in_a_command_refuses_the_whole_write(self):
        plan = {
            'commands': [{'argv': ['psql', 'postgres://u:hunter2@db/app']}],
            'end_check': [{'kind': 'file_exists', 'path': 'x'}],
        }
        res = self._post('record', _body(plan=plan))
        self.assertEqual(res.status_code, 400)
        self.assertIn('must never record', res.json()['detail'])
        self.assertFalse(ProjectSetupRecipe.objects.filter(project=self.project).exists())

    def test_a_secret_quoted_in_the_runbook_refuses_too(self):
        res = self._post('record', _body(runbook='Run `psql postgres://u:hunter2@db/app`\n'))
        self.assertEqual(res.status_code, 400)
        self.assertIn('must never record', res.json()['detail'])

    # -- the happy path, and what makes it worth anything -----------------------------------
    def test_a_verified_run_is_recorded_and_read_back(self):
        self.assertEqual(self._post('record', _body()).status_code, 200)
        out = self._status().json()
        self.assertIn('npm ci', out['runbook'])

    def test_a_cloud_project_is_never_replayable(self):
        """`replayable` drives a "Start it up" button, and `/setup/run/` here is a 400.

        A cloud project has no long-lived machine to start into — the sandbox a capture ran in
        is destroyed at the end of the run. Reporting a plan's commands as replayable put a
        second primary action on the dock that could only ever post into a refusal.
        """
        self._post('record', _body())
        with _cage_on():
            self.assertFalse(self._status().json()['replayable'])

    def test_a_teammate_gets_it_without_committing_anything(self):
        """The whole reason the row is the artifact here rather than a mirror of a file.

        A cloud project has no checkout, so there is nothing for anyone to commit and no git to
        carry it. Any member of the workspace reads what the owner proved.
        """
        self._post('record', _body())
        other = Client()
        other.force_login(self.mate)
        out = other.get(f'/api/devtools/setup/status/?project_id={self.project.id}').json()
        self.assertIn('npm ci', out['runbook'])

    def test_forget_removes_both_halves(self):
        self._post('record', _body())
        self.assertTrue(self._post('forget').json()['forgotten'])
        out = self._status().json()
        self.assertEqual(out['runbook'], '')
        self.assertFalse(out['replayable'])

    def test_forget_says_what_it_did_not_undo(self):
        self._post('record', _body())
        self.assertIn('thrown away', self._post('forget').json()['note'])

    # -- the body flags ----------------------------------------------------------------------
    def test_a_stop_never_starts_a_capture(self):
        """Stop rides the capture body -- `{"stop": true}` -- and once cloned the repo and
        queued a run: spending money to do the opposite of what was asked. Stopping nothing is
        not an error, and it starts nothing."""
        with mock.patch('devtools.host_work.enqueue') as enqueued:
            res = self._post('capture', {'stop': True})
            frames = _frames(res)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(frames, [{'kind': 'done', 'stopped': True, 'detail': mock.ANY}])
        self.assertIn('nothing to stop', frames[0]['detail'])
        enqueued.assert_not_called()

    def test_an_unknown_flag_is_refused_rather_than_ignored(self):
        """An unknown key meant "start a capture" once. It must never mean it again."""
        with mock.patch('devtools.host_work.enqueue') as enqueued:
            res = self._post('capture', {'abandon': True})
        self.assertEqual(res.status_code, 400)
        self.assertIn('abandon', res.json()['detail'])
        enqueued.assert_not_called()

    # -- the door exists, and it is shut ----------------------------------------------------
    def test_starting_it_up_refuses_while_no_box_may_serve_it(self):
        res = self._post('run')
        self.assertEqual(res.status_code, 400)
        self.assertIn('has none of its own', res.json()['detail'])

    def test_the_refusal_names_who_can_do_it_today(self):
        # R375: every failure ends in something a person can act on. "Not yet" on its own is
        # not actionable; "a teammate on their own machine can" is.
        self.assertIn('own machine', self._post('run').json()['detail'])

    # -- the flag the whole plane hangs off --------------------------------------------------
    def test_status_does_not_offer_what_this_box_cannot_do(self):
        """THE surprise this closes.

        `/setup/status/` used to answer `supported: true` on every box, including one with no
        cage at all — so the panel offered a capture that could only ever be accepted and then
        silently do nothing.
        """
        with _cage_off():
            out = self._status().json()
        self.assertFalse(out['supported'])
        self.assertEqual(out['reason'], setup_store.CAGE_OFF)

    def test_status_offers_it_once_the_box_is_allowed(self):
        with _cage_on():
            out = self._status().json()
        self.assertTrue(out['supported'])
        self.assertFalse(out['running'])

    def test_a_box_run_is_stoppable_and_says_it_is_sandboxed(self):
        """The frontend reads `can_stop` alone for Stop, the correction lane and the
        transcript -- a box streams its frames and obeys a cancel, so all three are real.
        `sandboxed` is for the words: nothing stays up after a sandbox run."""
        with _cage_on():
            out = self._status().json()
        self.assertTrue(out['can_stop'])
        self.assertTrue(out['sandboxed'])

    def test_capture_refuses_before_it_clones_when_the_cage_is_off(self):
        with (
            _cage_off(),
            mock.patch('devtools.host_work.enqueue') as enqueued,
        ):
            res = self._post('capture')
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.json()['detail'], setup_store.CAGE_OFF)
        enqueued.assert_not_called()
        self.assertFalse(ProjectSetupRecipe.objects.filter(project=self.project).exists())

    def test_capture_says_so_when_there_is_no_usable_github(self):
        """Refused in the REQUEST, where the person can read it — not on a worker."""
        with _cage_on(), mock.patch('devtools.host_work.enqueue') as enqueued:
            res = self._post('capture')
        self.assertEqual(res.status_code, 400)
        self.assertIn('GitHub', res.json()['detail'])
        enqueued.assert_not_called()
        self.assertFalse(ProjectSetupRecipe.objects.filter(project=self.project).exists())

    # -- the stream the one shared client speaks ---------------------------------------------
    def test_capture_answers_in_the_frames_the_client_parses(self):
        """THE bug this block exists for.

        There is exactly ONE setup client and it is plane-blind: it POSTs, reads the body as a
        byte stream and skips every line that is not `data: `. A plain `{"started": true}`
        under a 200 made every line get skipped, so the panel hung for three minutes and then
        said the run had gone quiet — about a run it had never been told started.
        """
        with _cage_on(), _github_ok(), _beats_now():
            res = self._post('capture')
            self.assertEqual(res.status_code, 200)
            self.assertEqual(res['content-type'], 'text/event-stream')
            self.assertEqual(res['X-Accel-Buffering'], 'no')
            first = _frames(res, 1)[0]
        self.assertEqual(first, {'kind': 'event', 'event': 'still_working'})

    def test_a_finished_run_ends_the_stream_with_exactly_one_terminal_frame(self):
        def finish(*_a, **_k):
            setup_store.record(
                self.project, runbook='# How to run acme', plan=_body()['plan'], verified=True
            )
            setup_store.release(self.project, state=ProjectSetupRecipe.RunState.DONE, reason='')

        with _cage_on(), _github_ok(), _beats_now(), _box(finish):
            res = self._post('capture')
            frames = list(_frames(res))
        terminal = [f for f in frames if f['kind'] in ('done', 'error')]
        self.assertEqual(len(terminal), 1)
        self.assertEqual(terminal[-1], frames[-1])
        self.assertTrue(terminal[0]['verified'])
        self.assertIn('How to run acme', terminal[0]['runbook'])
        # The worker already wrote the row. Without this the panel offers Save, the person
        # presses it, and a second write lands on top of the one that is already there.
        self.assertTrue(terminal[0]['stored'])

    def test_a_failed_run_ends_in_an_error_frame_carrying_the_rows_own_sentence(self):
        def fail(*_a, **_k):
            setup_store.release(
                self.project,
                state=ProjectSetupRecipe.RunState.FAILED,
                reason='the project never came up',
            )

        with _cage_on(), _github_ok(), _beats_now(), _box(fail):
            frames = list(_frames(self._post('capture')))
        self.assertEqual(
            frames[-1],
            {'kind': 'error', 'detail': 'the project never came up', 'blocked': False},
        )

    def test_a_blocked_run_ends_in_a_frame_that_says_a_retry_will_not_help(self):
        # The agent's own sentence, verbatim: a wall a retry cannot move, and the box reports
        # it as `blocked` so the surface offers what helps instead of a Try-again.

        def blocked(*_a, **_k):
            setup_store.release(
                self.project,
                state=ProjectSetupRecipe.RunState.FAILED,
                reason=_BLOCKED_REASON,
                blocked=True,
            )

        with _cage_on(), _github_ok(), _beats_now(), _box(blocked):
            frames = list(_frames(self._post('capture')))
        self.assertTrue(frames[-1]['blocked'])
        self.assertEqual(frames[-1]['detail'], _BLOCKED_REASON)

    def test_a_second_press_is_a_refusal_with_no_stream_behind_it(self):
        """A refusal has to be a real HTTP status, not a 200 carrying an error frame."""
        with _cage_on(), _github_ok(), _beats_now(), _box(lambda *a, **k: None):
            self._post('capture')
            res = self._post('capture')
        self.assertEqual(res.status_code, 400)
        self.assertIn('already running', res.json()['detail'])
        self.assertNotEqual(res['content-type'], 'text/event-stream')

    # -- what the poller sees while it goes --------------------------------------------------
    def test_status_reports_the_run_then_the_attempt_that_ended_it(self):
        with _cage_on(), _github_ok(), _beats_now(), _box(lambda *a, **k: None):
            self._post('capture')
            out = self._status().json()
            self.assertTrue(out['running'])
            self.assertEqual(out['running_origin'], 'manual')
            self.assertEqual(out['running_kind'], 'capture')
            setup_store.release(
                self.project,
                state=ProjectSetupRecipe.RunState.FAILED,
                reason='the project never came up',
            )
            out = self._status().json()
        self.assertFalse(out['running'])
        self.assertEqual(out['last_attempt']['reason'], 'the project never came up')


class DeploymentCapabilityTest(TestCase):
    """`/me/` says whether this deployment has a setup cage at all.

    The create modal is the caller with no project id: the checkbox it draws decides something
    about a project that does not exist yet, so the per-project `/setup/status/` cannot answer
    it. Two channels, each at its natural scope, and both read the same constant.

    Run: infra/scripts/backend_tests.sh devtools.tests.test_setup_cloud
    """

    def setUp(self):
        self.user = User.objects.create_user('owner', 'owner@example.com', 'pw')
        self.client = Client()
        self.client.force_login(self.user)

    def _me(self):
        return self.client.get('/api/devtools/me/').json()

    def test_a_deployment_that_switched_the_cage_off_does_not_advertise_one(self):
        with _cage_off():
            self.assertFalse(self._me()['setup_cage'])

    def test_a_deployment_that_says_nothing_has_a_cage(self):
        """Self-hosters get it by default; only an explicit `0` (varic.ai) turns it off."""
        env = {k: v for k, v in os.environ.items() if k != _setup_cage().ENABLED_ENV}
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertTrue(self._me()['setup_cage'])

    def test_both_planes_read_one_constant(self):
        """`/me/` used to import `orchestrator` for this -- a module not in the backend image,
        so the session endpoint 500ed for every user on the real box. Both read setup_core."""
        from .. import setup_flag

        self.assertEqual(setup_flag.ENABLED_ENV, _setup_cage().ENABLED_ENV)
        with _cage_off():
            self.assertFalse(setup_flag.cage_enabled())
            with self.assertRaises(_setup_cage().SetupCageDisabled):
                _setup_cage().require_enabled()

    def test_a_deployment_with_a_cage_says_so(self):
        with _cage_on():
            self.assertTrue(self._me()['setup_cage'])
