"""A local project is answered where its folder is, and refused everywhere else.

`local_box.runs_here(project)` is the one question: is this project assigned to the box
marked "this computer". The desktop profile makes that box when a local project is created
from a folder; hosted never does.

  * HostedTwin -- a LOCAL project with no such box (every hosted one, and a desktop one
    created without a folder) keeps each answer it has today, to the byte: the checklist is
    a 409, the scan claim a 204, the rulebook says the cloud cannot scan it, the runner pane
    says local execution, lessons are off, and GitHub alone is its credential gate.
  * OnThisComputer -- the same routes read this computer: a four-step checklist with the
    folder where a cloud project has its box, a runner pane that follows the runner's own
    polling, and a rulebook scan that needs the scan's model and no GitHub at all.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_runs_here
"""

import os
import shutil
import tempfile
from datetime import timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch

from django.contrib.auth.models import User
from django.test import TestCase, override_settings, tag
from django.utils import timezone

from .. import api, local_box
from ..api import core_rulebook
from ..factories import (
    _PRIMARY_KEY,
    _anthropic_ok,
    _gh_ok,
    attach_box,
    give_anthropic,
    give_github,
    mkproject,
)
from ..models import Project, ProjectRulebook, RunnerToken
from .test_box_inproc import _git

TOKEN = 'sk-ant-oat-FAKE-not-a-real-token'
LOCAL = Project.ExecutionMode.LOCAL


@override_settings(CREDENTIAL_ENCRYPTION_KEY=_PRIMARY_KEY, MODEL_ACCESS_SUBSCRIPTION_STORE=True)
class _Base(TestCase):
    def setUp(self):
        for name, verdict in (
            ('_validate_github_token', _gh_ok()),
            ('_validate_anthropic_key', _anthropic_ok()),
        ):
            patcher = patch(f'devtools.api.{name}', return_value=verdict)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.user = User.objects.create_user('here', 'here@example.com', 'pw')
        self.client.force_login(self.user)

    def local_project(self, access=Project.ModelAccess.SUBSCRIPTION, **fields):
        fields.setdefault('name', 'Mine')
        return mkproject(owner=self.user, execution_mode=LOCAL, model_access=access, **fields)

    def get(self, project, path):
        return self.client.get(f'/api/devtools/projects/{project.id}/{path}')

    def post(self, project, path):
        return self.client.post(f'/api/devtools/projects/{project.id}/{path}')

    def next_scan(self, project):
        token = RunnerToken.objects.get_or_create(project=project)[0].token
        return self.client.get(
            '/api/devtools/runner/next-scan/', HTTP_AUTHORIZATION=f'Bearer {token}'
        )

    def store_subscription(self, project):
        res = self.client.put(
            f'/api/devtools/projects/{project.id}/credentials/',
            {'claude_oauth_token': TOKEN},
            content_type='application/json',
        )
        self.assertEqual(res.status_code, 200, res.content)


@tag('desktop')
class HostedTwin(_Base):
    """No "this computer" box: every answer is the one a LOCAL project gets today."""

    def setUp(self):
        super().setUp()
        self.project = self.local_project(github_repo='acme/web', reasoningbank_mode='on')
        give_github(self.project, validated=True)
        give_anthropic(self.project, validated=True)
        self.rb = ProjectRulebook.objects.create(project=self.project, scan_state='pending')

    def test_it_does_not_run_here(self):
        self.assertFalse(local_box.runs_here(self.project))
        # Nor does a project on an ordinary box, cloud or local.
        attach_box(self.project)
        self.assertFalse(local_box.runs_here(self.project))

    def test_the_checklist_is_still_refused(self):
        res = self.get(self.project, 'readiness/')
        self.assertEqual(res.status_code, 409)
        self.assertEqual(
            res.content,
            b'{"code": "local_project", "detail": "This project runs on this computer, '
            b'so it does not use a worker."}',
        )

    def test_its_scan_is_never_handed_to_a_runner(self):
        res = self.next_scan(self.project)
        self.assertEqual((res.status_code, res.content), (204, b''))
        self.rb.refresh_from_db()
        self.assertEqual((self.rb.scan_state, self.rb.scan_attempts), ('pending', 0))

    def test_the_rulebook_still_says_the_cloud_cannot_scan_it(self):
        RunnerToken.objects.create(project=self.project, last_seen_at=timezone.now())
        self.assertEqual(core_rulebook._rulebook_runner_liveness(self.project), 'local')
        body = self.get(self.project, 'rulebook/').json()
        self.assertEqual(
            (body['scan_status'], body['pending_stale']),
            ('This project runs on your own machine — the cloud cannot scan it', True),
        )

    def test_the_runner_pane_still_says_local_execution(self):
        RunnerToken.objects.create(project=self.project, last_seen_at=timezone.now())
        self.assertEqual(
            self.get(self.project, 'runner/').json(),
            {
                'state': 'pending',
                'up': False,
                'desired': 'absent',
                'desired_generation': 0,
                'observed_generation': 0,
                'systemd_active': False,
                'healthy': False,
                'last_status_at': None,
                'last_error': '',
                'host': '',
                'slug': '',
                'attempt': 0,
                'max_attempts': 0,
                'next_retry_at': None,
                'status_label': 'Local execution — no cloud runner',
                'serving': False,
                'can_retry': False,
                'override': '',
                'override_by': '',
                'override_at': None,
                'activity': '',
            },
        )

    def test_lessons_stay_off(self):
        self.assertEqual(self.project.effective_reasoningbank_mode(), 'off')

    def test_github_alone_is_still_its_scan_gate(self):
        # GitHub is the workspace's: a project with none lives in a workspace with none.
        from ..api.workspaces import create_workspace_with_owner

        other, _ = create_workspace_with_owner(self.user, 'No GitHub', 'no-github')
        bare = self.local_project(
            name='No GitHub', access=Project.ModelAccess.API_KEY, workspace=other
        )
        ProjectRulebook.objects.create(project=bare, scan_state='ready')
        self.assertTrue(api.scan_claimable(self.project))
        self.assertFalse(api.scan_claimable(bare))
        res = self.post(bare, 'rulebook/rescan/')
        self.assertEqual(res.status_code, 409)
        self.assertEqual(
            res.json()['detail'], 'Valid GitHub access is required to regenerate the rulebook.'
        )

    def test_a_scan_gate_is_the_run_gate_for_every_project_not_here(self):
        cloud = mkproject(owner=self.user, name='Cloud', github_repo='acme/api')
        for project in (cloud, self.project):
            for verdict in (True, False):
                with patch('devtools.api._credentials_valid', return_value=verdict) as gate:
                    self.assertIs(api.scan_claimable(project), verdict)
                    gate.assert_called_once_with(project)


@tag('desktop')
@override_settings(BOX_RPC_TRANSPORT='inproc')
class _Here(_Base):
    """A project created from a folder on this computer. No tests of its own:
    `test_runs_here_2` builds on it too."""

    def setUp(self):
        super().setUp()
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix='here-'))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        home = Path(self.tmp, 'home')
        home.mkdir()
        env = patch.dict(os.environ, {'HOME': str(home)})
        env.start()
        self.addCleanup(env.stop)
        self.repo = Path(self.tmp, 'repo')
        self.repo.mkdir()
        (self.repo / 'notes.txt').write_text('committed\n')
        _git(self.repo, 'init', '-q', '-b', 'main')
        _git(self.repo, 'add', '-A')
        _git(self.repo, 'commit', '-q', '-m', 'first')
        self.project = self.here()
        self.rb = ProjectRulebook.objects.create(project=self.project, scan_state='pending')

    def here(self, **fields):
        project = self.local_project(**fields)
        local_box.attach(project, str(self.repo))
        return project

    def steps(self, project=None):
        res = self.get(project or self.project, 'readiness/')
        self.assertEqual(res.status_code, 200, res.content)
        return res.json(), {s['key']: s for s in res.json()['steps']}

    def polled(self, ago=timedelta(seconds=5)):
        RunnerToken.objects.update_or_create(
            project=self.project, defaults={'last_seen_at': timezone.now() - ago}
        )


@tag('desktop')
class OnThisComputer(_Here):
    # ── the checklist ────────────────────────────────────────────────────────────
    def test_the_checklist_has_the_folder_where_a_cloud_project_has_its_box(self):
        self.assertTrue(local_box.runs_here(self.project))
        body, steps = self.steps()
        self.assertEqual(list(steps), ['credentials', 'repo', 'rulebook', 'setup'])
        self.assertEqual(
            set(body), {'complete', 'done_count', 'total', 'poll_s', 'workspace_id', 'box', 'steps'}
        )
        # No box and no workspace: the panel offers no server to connect.
        self.assertEqual((body['box'], body['workspace_id'], body['total']), (None, None, 4))
        self.assertEqual(
            (steps['repo']['state'], steps['repo']['title'], steps['repo']['detail']),
            ('done', 'Project folder', str(self.repo)),
        )
        for step in steps.values():
            self.assertEqual(set(step), {'key', 'state', 'title', 'detail', 'reason', 'action'})

    def test_a_folder_that_was_moved_fails_its_step_and_blocks_the_rulebook(self):
        shutil.move(str(self.repo), str(Path(self.tmp, 'elsewhere')))
        _, steps = self.steps()
        self.assertEqual(
            (steps['repo']['state'], steps['repo']['title'], steps['repo']['detail']),
            ('failed', 'Can’t read the project folder', str(self.repo)),
        )
        self.assertEqual(
            (steps['rulebook']['state'], steps['rulebook']['detail']),
            ('blocked', 'Needs the project folder first'),
        )

    def test_a_folder_that_is_no_longer_a_git_repository_fails_its_step(self):
        shutil.rmtree(self.repo / '.git')
        _, steps = self.steps()
        self.assertEqual(
            (steps['repo']['state'], steps['repo']['title']), ('failed', 'Not a git repository')
        )

    def test_a_git_folder_emptied_after_create_is_not_a_repository(self):
        shutil.rmtree(self.repo / '.git')
        (self.repo / '.git').mkdir()
        _, steps = self.steps()
        self.assertEqual(
            (steps['repo']['state'], steps['repo']['title']), ('failed', 'Not a git repository')
        )
        self.assertEqual(steps['rulebook']['state'], 'blocked')

    def test_a_folder_replaced_by_a_linked_worktree_says_to_use_the_main_folder(self):
        main = Path(self.tmp, 'main')
        shutil.move(str(self.repo), str(main))
        _git(main, 'worktree', 'add', '-q', '-b', 'side', str(self.repo))
        _, steps = self.steps()
        self.assertEqual(
            (steps['repo']['state'], steps['repo']['title']),
            ('failed', 'Not the repository’s main folder'),
        )
        self.assertIn('main folder', steps['repo']['reason'])

    def test_nothing_chosen_asks_to_choose_an_ai_and_names_no_vendor(self):
        # Varic works on any model: a project nobody chose an AI for names no vendor (R577).
        Project.objects.filter(pk=self.project.pk).update(harness_id=None)
        self.project.refresh_from_db()
        _, steps = self.steps()
        self.assertEqual(
            [steps['credentials'][k] for k in ('state', 'title', 'detail')],
            ['todo', 'Choose this project’s AI', 'No AI chosen'],
        )

    def test_the_claude_step_follows_the_stored_subscription(self):
        Project.objects.filter(pk=self.project.pk).update(harness_id='claude')
        _, steps = self.steps()
        self.assertEqual(
            [steps['credentials'][k] for k in ('state', 'title', 'detail')],
            ['todo', 'Connect Claude', 'Claude subscription · Not connected'],
        )
        self.assertEqual(
            (steps['rulebook']['state'], steps['rulebook']['detail']),
            ('queued', 'Starts once model access is connected.'),
        )
        self.store_subscription(self.project)
        _, steps = self.steps()
        self.assertEqual(
            (steps['credentials']['state'], steps['credentials']['detail']),
            # The Integrations row's own line for this state, word for word.
            ('done', 'Claude subscription · Saved — checked on the first run'),
        )

    def test_setup_is_offered_on_this_computer_once_the_folder_is_there(self):
        self.store_subscription(self.project)
        self.rb.scan_state, self.rb.system_md = 'ready', '## tests\n\n### where\n\nIn tests/.'
        self.rb.save()
        body, steps = self.steps()
        self.assertEqual(
            steps['setup'],
            {
                'key': 'setup',
                'state': 'todo',
                'title': 'Set up how to run this project',
                'detail': 'About 5–15 minutes on this computer',
                'reason': 'Works out how to install, run and check this project, so varic '
                'can verify its own changes. It works in a temporary copy and never changes '
                'your folder.',
                'action': 'start_setup',
            },
        )
        self.assertEqual(
            (steps['rulebook']['state'], steps['rulebook']['detail']), ('done', 'Ready · 1 rule')
        )
        # Three of four, and never "all set" while setup cannot run here.
        self.assertEqual((body['done_count'], body['complete']), (3, False))

    def test_a_queued_scan_says_whether_anything_here_will_pick_it_up(self):
        self.store_subscription(self.project)
        _, steps = self.steps()
        self.assertEqual(
            steps['rulebook']['detail'], 'Queued. Starts when varic is running this project here.'
        )
        self.polled()
        body, steps = self.steps()
        self.assertEqual(steps['rulebook']['detail'], 'Queued. Starts on its own on this computer.')
        self.assertEqual(body['poll_s'], 5)

    def test_a_failed_scan_says_why_and_offers_to_try_again(self):
        self.store_subscription(self.project)
        self.rb.scan_state, self.rb.scan_error = 'failed', 'scan timed out\nmore'
        self.rb.save()
        _, steps = self.steps()
        self.assertEqual(
            (steps['rulebook']['state'], steps['rulebook']['detail'], steps['rulebook']['action']),
            ('failed', 'scan timed out', 'retry_rulebook'),
        )

    # ── the runner pane ──────────────────────────────────────────────────────────
    def test_the_runner_pane_follows_the_runner_on_this_computer(self):
        down = self.get(self.project, 'runner/').json()
        self.assertEqual(
            (down['up'], down['state'], down['status_label'], down['last_status_at']),
            (False, 'pending', 'Not running on this computer', None),
        )
        self.polled()
        up = self.get(self.project, 'runner/').json()
        self.assertEqual(
            (up['up'], up['state'], up['status_label'], up['activity'], up['host']),
            (True, 'up', 'Running on this computer', 'Idle', local_box.NAME),
        )
        self.assertEqual(up['desired'], 'absent')
        # A runner that stopped is said to have stopped within a minute, not ten.
        self.polled(ago=timedelta(seconds=61))
        gone = self.get(self.project, 'runner/').json()
        self.assertEqual(
            (gone['up'], gone['healthy'], gone['status_label']),
            (False, False, 'Not running on this computer'),
        )

    # ── the scan ─────────────────────────────────────────────────────────────────
    def test_a_scan_is_claimed_on_the_subscription_with_no_github_at_all(self):
        self.assertEqual(self.next_scan(self.project).status_code, 204)
        self.store_subscription(self.project)
        self.assertFalse(api._credential_status_out(self.project).github_set)
        res = self.next_scan(self.project)
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.json()['project_id'], self.project.id)
        self.assertTrue(res.json()['agent_models']['auditor'])
        self.rb.refresh_from_db()
        self.assertEqual(self.rb.scan_state, 'scanning')
        # Single-flight still holds.
        self.assertEqual(self.next_scan(self.project).status_code, 204)

    def test_on_an_api_key_github_is_not_enough_the_scan_needs_its_model(self):
        project = self.here(name='Keyed', access=Project.ModelAccess.API_KEY)
        ProjectRulebook.objects.create(project=project, scan_state='pending')
        give_github(project, validated=True)
        # Nothing is pushed from here: neither gate takes GitHub for the model.
        self.assertFalse(api._credentials_valid(project))
        self.assertEqual(self.next_scan(project).status_code, 204)
        give_anthropic(project, validated=True)
        self.assertTrue(api._credentials_valid(project))
        self.assertEqual(self.next_scan(project).status_code, 200)

    def test_an_auditor_on_another_vendor_needs_that_vendors_key(self):
        self.store_subscription(self.project)
        with patch('devtools.api._scan_agent_models', return_value={'auditor': 'gpt-5.5'}):
            with patch(
                'devtools.api.core_credentials._catalog_provider_for', return_value='openai'
            ):
                self.assertFalse(api.scan_claimable(self.project))
                status = MagicMock(provider_keys_set=['openai'])
                with patch('devtools.api._credential_status_out', return_value=status):
                    self.assertTrue(api.scan_claimable(self.project))

    def test_rescan_asks_for_the_model_never_for_github(self):
        self.rb.scan_state = 'ready'
        self.rb.save()
        res = self.post(self.project, 'rulebook/rescan/')
        self.assertEqual(res.status_code, 409)
        self.assertEqual(
            res.json()['detail'],
            'Connect the model this project uses before regenerating the rulebook.',
        )
        self.store_subscription(self.project)
        res = self.post(self.project, 'rulebook/rescan/')
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.json()['scan_state'], 'pending')

    def test_the_rulebook_status_reads_this_computers_runner(self):
        self.store_subscription(self.project)
        self.assertEqual(core_rulebook._rulebook_runner_liveness(self.project), 'never')
        self.polled()
        self.assertEqual(core_rulebook._rulebook_runner_liveness(self.project), 'live')
        body = self.get(self.project, 'rulebook/').json()
        self.assertEqual((body['scan_status'], body['pending_stale']), ('Queued', False))

    def test_a_dirty_scan_revision_still_counts_drift_from_the_commit_it_stood_on(self):
        self.project.github_repo = 'acme/web'
        self.project.save(update_fields=['github_repo'])
        give_github(self.project, validated=True)
        self.rb.last_scan_commit = 'abc123-dirty'
        answer = MagicMock(status_code=200, json=lambda: {'ahead_by': 3})
        core_rulebook._rulebook_drift_cache.clear()
        self.addCleanup(core_rulebook._rulebook_drift_cache.clear)
        with patch('requests.get', return_value=answer) as get:
            self.assertEqual(core_rulebook._commits_behind(self.project, self.rb), 3)
        self.assertTrue(get.call_args.args[0].endswith('/repos/acme/web/compare/abc123...main'))

    # ── lessons ──────────────────────────────────────────────────────────────────
    def test_lessons_follow_the_projects_own_setting(self):
        self.assertEqual(
            self.project.effective_reasoningbank_mode(), self.project.reasoningbank_mode
        )
        self.project.reasoningbank_mode = 'on'
        self.assertEqual(self.project.effective_reasoningbank_mode(), 'on')
