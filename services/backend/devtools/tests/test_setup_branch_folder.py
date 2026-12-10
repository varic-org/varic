"""A folder on this computer: the branch question is about what is checked out (R744).

Setup in a person's folder runs on its checked-out HEAD, and Varic never switches a working
copy. So the question names the checked-out branch, warns when it is not the repository's
default (`origin/HEAD`), and offers no other branch: the person checks one out and presses
Set up again. A real clone in a temp dir, read through the real executor (inproc).

Run: infra/scripts/backend_tests.sh devtools.tests.test_setup_branch_folder
"""

import os
import shutil
import tempfile
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase, override_settings, tag

from credentials_core import ANTHROPIC, ANTHROPIC_SUBSCRIPTION

from .. import local_box, setup_follow, setup_inbox
from ..credresolve import write_secret
from ..factories import mkproject
from ..models import Project
from .test_box_inproc import _git

CAGE_OFF = patch.dict(os.environ, {'VARIC_SETUP_CAGE_ENABLED': '0'})


@tag('desktop')
@override_settings(BOX_RPC_TRANSPORT='inproc', MODEL_ACCESS_SUBSCRIPTION_STORE=True)
class AFolderIsAskedAboutWhatIsCheckedOut(TestCase):
    def setUp(self):
        tmp = os.path.realpath(tempfile.mkdtemp(prefix='folder-branch-'))
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        env = patch.dict(os.environ, {'HOME': str(Path(tmp, 'home'))})
        env.start()
        self.addCleanup(env.stop)
        origin = Path(tmp, 'origin')
        origin.mkdir()
        _git(origin, 'init', '-q', '-b', 'trunk')
        (origin / 'a.txt').write_text('a\n')
        _git(origin, 'add', '-A')
        _git(origin, 'commit', '-q', '-m', 'one')
        _git(origin, 'branch', 'feature')
        self.repo = Path(tmp, 'repo')
        _git(tmp, 'clone', '-q', str(origin), str(self.repo))
        _git(self.repo, 'checkout', '-q', 'feature')

        self.user = User.objects.create_user('me', 'me@example.com', 'pw')
        self.client.force_login(self.user)
        self.project = mkproject(
            owner=self.user,
            name='Mine',
            execution_mode='local',
            model_access='subscription',
            branch_from='',
            branch_confirmed_at=None,
        )
        local_box.attach(self.project, str(self.repo))
        local_box.mint_local_token(self.project.box)
        write_secret(self.project, ANTHROPIC, 'sk-ant-oat-FAKE-folder', kind=ANTHROPIC_SUBSCRIPTION)

    def capture(self, body=None):
        frames = iter([setup_follow.sse({'kind': 'event', 'event': 'still_working'})])
        with CAGE_OFF, patch('devtools.setup_follow.watch', return_value=frames):
            return self.client.post(
                f'/api/devtools/setup/capture/?project_id={self.project.id}',
                body or {},
                content_type='application/json',
            )

    def ask(self, body=None):
        r = self.capture(body)
        self.assertEqual(r.status_code, 202, r.content)
        return r.json()['asks'][0]

    def head(self):
        return _git(self.repo, 'symbolic-ref', '-q', 'HEAD').strip()

    def test_it_shows_the_checked_out_branch_and_warns_it_is_not_the_default(self):
        ask = self.ask()
        self.assertIn('Setup runs on `feature`, the branch checked out', ask['question'])
        self.assertIn("not the repository's default branch `trunk`", ask['question'])
        self.assertEqual(ask['options'], ['Yes, set up `feature`'])
        self.assertEqual(self.head(), 'refs/heads/feature')

    def test_yes_confirms_the_checked_out_branch_and_never_switches_the_folder(self):
        ask = self.ask()
        r = self.capture({'answer': {'id': ask['id'], 'value': ask['options'][0]}})
        self.assertNotIn('asks', r.json(), r.content)  # the run starts (queued: no agent here)
        self.assertTrue(setup_follow.active_unit(self.project))
        self.project.refresh_from_db()
        # The setup's confirmation only: the project's default stays origin/HEAD.
        self.assertEqual(
            (self.project.default_branch, self.project.branch_from), ('trunk', 'folder')
        )
        self.assertIsNone(self.project.branch_confirmed_at)
        self.assertEqual(setup_inbox._row(self.project).run_detail['folder_branch'], 'feature')
        self.assertEqual(self.head(), 'refs/heads/feature')
        self.assertNotIn('asks', self.capture().json())  # confirmed: not asked again
        # The run's end and the next run's claim keep the setup's confirmation.
        from .. import setup_store
        from ..models import ProjectSetupRecipe

        setup_store.release(self.project, state=ProjectSetupRecipe.RunState.DONE, reason='')
        self.assertTrue(setup_store.claim(self.project))
        self.assertEqual(setup_inbox._row(self.project).run_detail['folder_branch'], 'feature')

    def test_another_branch_by_name_is_not_switched_to(self):
        ask = self.ask()
        again = self.ask({'answer': {'id': ask['id'], 'value': 'trunk'}})
        self.assertIn('`trunk` is not checked out in this folder', again['question'])
        # The note says it once: the warning that repeats it is not on the re-ask.
        self.assertEqual(again['question'].count('press Set up again'), 1, again['question'])
        self.assertNotIn('folder_branch', setup_inbox._row(self.project).run_detail)
        self.assertEqual(self.head(), 'refs/heads/feature')

    def test_skip_is_asked_again_and_never_read_as_a_branch(self):
        skipped = 'Skipped — I haven’t decided. Don’t do it, or take the safe path and tell me what you chose.'
        ask = self.ask()
        again = self.ask({'answer': {'id': ask['id'], 'value': skipped}})
        self.assertTrue(again['question'].startswith('Setup starts once a branch is chosen.'))
        self.assertNotIn('Skipped', again['question'])
        self.assertNotIn('folder_branch', setup_inbox._row(self.project).run_detail)
        self.assertFalse(setup_follow.active_unit(self.project))
        self.assertEqual(Project.objects.get(pk=self.project.pk).default_branch, 'trunk')

    def test_on_the_default_branch_there_is_no_warning(self):
        _git(self.repo, 'checkout', '-q', 'trunk')
        ask = self.ask()
        self.assertIn('Setup runs on `trunk`', ask['question'])
        self.assertNotIn('not the repository', ask['question'])

    def test_switching_the_folder_after_a_question_asks_about_the_new_branch(self):
        old = self.ask()
        _git(self.repo, 'checkout', '-q', 'trunk')
        new = self.ask()
        self.assertNotEqual(old['id'], new['id'])
        self.assertEqual(new['options'], ['Yes, set up `trunk`'])
        from setup_core import transcript as tx

        pending = tx.pending(setup_inbox.transcript(setup_inbox._row(self.project)))
        self.assertEqual([a['id'] for a in pending], [new['id']])

    def test_switching_the_folder_after_confirming_asks_again(self):
        ask = self.ask()
        self.capture({'answer': {'id': ask['id'], 'value': ask['options'][0]}})
        _git(self.repo, 'checkout', '-q', 'trunk')
        self.assertIn('Setup runs on `trunk`', self.ask()['question'])
