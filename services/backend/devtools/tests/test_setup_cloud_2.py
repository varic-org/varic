"""Cloud setup, second file: the deployment-wide cap, the body flags, and the shapes.

Split from `test_setup_cloud.py` at the 500-line ceiling; the helpers are imported from it.
What this file pins is what the fix pass after the first review added: the full status shape
on a project that said no, forget ending a run in progress, the terminal frame carrying the
run's own words, and the watcher letting go under gunicorn's timeout.

Run: infra/scripts/backend_tests.sh devtools.tests.test_setup_cloud_2
"""

from django.contrib.auth.models import User
from django.test import Client, TestCase
from django.utils import timezone

from .. import setup_follow, setup_store
from ..factories import attach_box, vendor_model
from ..models import Project, ProjectSetupRecipe, Workspace, WorkspaceMembership
from .test_setup_cloud import _beats_now, _body, _box, _cage_on, _frames, _github_ok


class CloudSetupShapesTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('owner', 'owner@example.com', 'pw')
        self.workspace = Workspace.objects.create(name='w', slug='w', created_by=self.user)
        WorkspaceMembership.objects.create(
            workspace=self.workspace, user=self.user, status=WorkspaceMembership.Status.ACTIVE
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

    def test_the_watcher_lets_go_under_every_ceiling_in_front_of_it(self):
        """gunicorn `--timeout 300` SIGKILLs a sync worker mid-stream; nginx reads for 300s."""
        self.assertLess(setup_follow.WATCH_S, 300)

    # -- the shapes --------------------------------------------------------------------------
    def test_setup_turned_off_still_answers_in_the_full_shape(self):
        self.project.setup_enabled = False
        self.project.save(update_fields=['setup_enabled'])
        out = self._status().json()
        self.assertFalse(out['supported'])
        for key in ('can_stop', 'running', 'runbook', 'plan', 'recipe'):
            self.assertIn(key, out)
        self.assertFalse(out['can_stop'])
        self.assertFalse(out['running'])

    def test_forget_ends_a_run_in_progress(self):
        """Forgetting mid-run must not leave a spinner over a project that was just wiped."""
        self._post('record', _body())
        setup_store.claim(self.project)
        with _cage_on():
            self.assertTrue(self._status().json()['running'])
            self.assertTrue(self._post('forget').json()['forgotten'])
            out = self._status().json()
        self.assertFalse(out['running'])
        self.assertNotIn('last_attempt', out)
        self.assertEqual(ProjectSetupRecipe.objects.get(project=self.project).run_detail, {})

    def test_a_blocked_attempt_is_painted_as_a_wall_on_status(self):
        setup_store.claim(self.project)
        setup_store.release(
            self.project,
            state=ProjectSetupRecipe.RunState.FAILED,
            reason='needs DATABASE_URL',
            blocked=True,
        )
        with _cage_on():
            out = self._status().json()
        self.assertTrue(out['last_attempt']['blocked'])

    def test_the_terminal_frame_carries_the_runs_own_words(self):
        """`why_partial`, `weak_check`, `invented` used to be hardcoded empty on the frame."""

        def finish(*_a, **_k):
            setup_store.record(
                self.project,
                runbook='# half',
                plan=_body()['plan'],
                verified=False,
                partial=True,
                machine={'where': 'cage', 'image': 'node:22', 'note': 'linux/amd64'},
            )
            setup_store.release(
                self.project,
                state=ProjectSetupRecipe.RunState.DONE,
                reason='',
                detail={
                    'why_partial': 'the page never said acme',
                    'weak_check': 'http_ok on / only',
                    'invented': [{'name': 'PORT', 'why': ''}],
                    'credential': 'project',
                },
            )

        with _cage_on(), _github_ok(), _beats_now(), _box(finish):
            frames = list(_frames(self._post('capture')))
        done = frames[-1]
        self.assertEqual(done['kind'], 'done')
        self.assertTrue(done['partial'])
        self.assertEqual(done['why_partial'], 'the page never said acme')
        self.assertEqual(done['weak_check'], 'http_ok on / only')
        self.assertEqual(done['invented'], [{'name': 'PORT', 'why': ''}])
        row = ProjectSetupRecipe.objects.get(project=self.project)
        self.assertEqual(row.verified_machine['note'], 'linux/amd64')

    def test_a_blocked_run_ends_in_the_agents_own_sentence(self):
        def blocked(*_a, **_k):
            setup_store.release(
                self.project,
                state=ProjectSetupRecipe.RunState.FAILED,
                reason='This needs a DATABASE_URL in the project env before it can start.',
                blocked=True,
                detail={'blocked_by': 'This needs a DATABASE_URL in the project env.'},
            )

        with _cage_on(), _github_ok(), _beats_now(), _box(blocked):
            frames = list(_frames(self._post('capture')))
        self.assertEqual(frames[-1]['kind'], 'error')
        self.assertTrue(frames[-1]['blocked'])
        self.assertIn('DATABASE_URL', frames[-1]['detail'])

    def test_save_records_the_body_the_page_sends(self):
        """The Save button posts the done frame's fields flat, the body the local plane takes.

        The cloud read only `plan`, so every Save from the page reached the writer with no end
        check and was refused as "nothing in it defines what working means" (2026-09-28)."""
        plan = _body()['plan']
        res = self._post(
            'record',
            {
                'runbook': '# How to run acme\n',
                'app_url': 'http://localhost:3000',
                'end_check': plan['end_check'],
                'commands': plan['commands'],
                'invented': [{'name': 'DATABASE_URL', 'why': 'no postgres here'}],
                'verified': False,
                'partial': True,
            },
        )
        self.assertEqual(res.status_code, 200, res.content)
        row = ProjectSetupRecipe.objects.get(project=self.project)
        self.assertEqual(row.plan['end_check'], plan['end_check'])
        self.assertEqual(row.plan['commands'], plan['commands'])
        self.assertEqual(row.plan['invented'][0]['name'], 'DATABASE_URL')
