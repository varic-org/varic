"""The Changes pane for a project that runs on this computer: read from the folder.

    infra/scripts/backend_tests_sqlite.sh devtools.tests.test_stream_changes_local

A REAL git repo in a temp dir, read through the real box agent (`BOX_RPC_TRANSPORT='inproc'`
-> `host_agent.executor`, op `git_changes`). Nothing is faked but the folder. Pinned:

  * the same payload hosted builds from GitHub, for every kind of change: added, modified,
    removed, renamed, binary -- and the diff DIRECTION (what the workstream's branch added
    to the branch it ships into, from their merge base);
  * what is COMMITTED on the workstream's branch is what is shown: the folder is checked out
    on another branch with an uncommitted edit, and neither is in the answer;
  * every way there can be nothing to show is a state and a sentence, never a 500;
  * the folder is byte-for-byte what it was afterwards, `.git` included;
  * a LOCAL project that does not run here (the hosted twin) keeps hosted's answer.
"""

import hashlib
import os
import shutil
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import Client, TestCase, override_settings, tag

from ..factories import mkproject
from ..local_folder_harness import HUGE_LINES, UNCOMMITTED, WORK, _Folder, _git
from ..models import RunSession


def _snapshot(root):
    """Every file under `root`, `.git` included: path -> (mode, sha256)."""
    out = {}
    for here, _dirs, names in os.walk(root):
        for name in names:
            path = os.path.join(here, name)
            if os.path.islink(path):
                out[path] = ('link', os.readlink(path))
            else:
                with open(path, 'rb') as fh:
                    out[path] = (os.stat(path).st_mode, hashlib.sha256(fh.read()).hexdigest())
    return out


@tag('desktop')
@override_settings(BOX_RPC_TRANSPORT='inproc')
class ChangesFromTheFolder(_Folder):
    def test_every_kind_of_change_in_the_shape_the_pane_renders(self):
        r = self.changes()
        self.assertEqual(r.status_code, 200, r.content)
        body = r.json()
        self.assertEqual(
            (body['state'], body['detail'], body['base_ref'], body['head_ref']),
            ('ready', '', 'main', WORK),
        )
        self.assertEqual(body['head_sha'], self.work_sha)
        self.assertEqual(body['compare_url'], '')
        self.assertFalse(body['files_truncated'])
        files = {f['path']: f for f in body['files']}
        self.assertEqual(
            sorted(files),
            ['app/new.py', 'app/new_name.py', 'app/pricing.py', 'gone.txt', 'huge.txt', 'logo.bin'],
        )
        self.assertEqual([f['path'] for f in body['files']], sorted(files))
        row = lambda p: {k: v for k, v in files[p].items() if k != 'path'}  # noqa: E731
        self.assertEqual(
            row('app/new.py'),
            dict(
                old_path='',
                status='added',
                additions=1,
                deletions=0,
                binary=False,
                patch_available=True,
            ),
        )
        self.assertEqual(
            row('app/pricing.py'),
            dict(
                old_path='',
                status='modified',
                additions=2,
                deletions=1,
                binary=False,
                patch_available=True,
            ),
        )
        self.assertEqual(
            row('gone.txt'),
            dict(
                old_path='',
                status='removed',
                additions=0,
                deletions=2,
                binary=False,
                patch_available=True,
            ),
        )
        self.assertEqual(
            row('app/new_name.py'),
            dict(
                old_path='app/old_name.py',
                status='renamed',
                additions=0,
                deletions=0,
                binary=False,
                patch_available=True,
            ),
        )
        self.assertEqual(
            row('logo.bin'),
            dict(
                old_path='',
                status='modified',
                additions=0,
                deletions=0,
                binary=True,
                patch_available=False,
            ),
        )
        self.assertEqual(body['additions'], 1 + 2 + HUGE_LINES)
        self.assertEqual(body['deletions'], 1 + 2)

    def test_what_main_gained_afterwards_and_what_is_not_committed_are_not_in_it(self):
        text = self.changes().content.decode() + self.patch_of('app/pricing.py').content.decode()
        self.assertNotIn('later_on_main', text)
        self.assertNotIn('scratch.txt', text)
        self.assertNotIn('never committed', text)

    def test_one_files_diff_is_the_committed_change(self):
        r = self.patch_of('app/pricing.py', head_sha=self.work_sha)
        self.assertEqual(r.status_code, 200, r.content)
        body = r.json()
        self.assertEqual(
            (body['path'], body['truncated'], body['head_sha']),
            ('app/pricing.py', False, self.work_sha),
        )
        self.assertIn('@@ -1,3 +1,4 @@', body['patch'])
        self.assertIn('-TAX = 2\n+TAX = 5\n', body['patch'])
        self.assertIn('+TIP = 4', body['patch'])

    def test_a_removed_file_shows_what_was_removed(self):
        self.assertIn('-going\n-away', self.patch_of('gone.txt').json()['patch'])

    def test_a_huge_diff_is_cut_at_the_cap_and_says_so(self):
        body = self.patch_of('huge.txt').json()
        self.assertTrue(body['truncated'])
        self.assertIn('diff truncated', body['patch'][-80:])
        self.assertLess(len(body['patch']), 400_000 + 100)
        self.assertIn('+row 0000000', body['patch'])

    def test_a_binary_file_and_a_file_that_did_not_change_have_no_diff(self):
        r = self.patch_of('logo.bin')
        self.assertEqual(r.status_code, 404)
        self.assertIn('binary', r.json()['detail'])
        for path in ('later_on_main.txt', 'no/such/file.py', ''):
            r = self.patch_of(path)
            self.assertEqual(r.status_code, 404, path)
            self.assertIn('not part of this workstream', r.json()['detail'])

    def test_a_branch_that_moved_since_the_list_was_read_is_a_409_with_the_new_sha(self):
        r = self.patch_of('app/pricing.py', head_sha='0' * 40)
        self.assertEqual(r.status_code, 409)
        self.assertEqual(r.json()['head_sha'], self.work_sha)

    def test_a_path_out_of_the_folder_or_shaped_like_an_option_reads_nothing(self):
        Path(self.tmp, 'outside.txt').write_text('NOT PART OF THE PROJECT\n')
        for path in ('../outside.txt', '/etc/passwd', '.git/config', '--output=' + self.tmp + '/x'):
            r = self.patch_of(path)
            self.assertIn(r.status_code, (404, 502), path)
            self.assertNotIn('NOT PART', r.content.decode())
        self.assertFalse(os.path.exists(os.path.join(self.tmp, 'x')))

    def test_a_branch_with_nothing_on_it_yet_is_empty(self):
        _git(self.repo, 'branch', 'runner/fresh', 'main')
        self.point_at(base_branch='runner/fresh')
        body = self.changes().json()
        self.assertEqual((body['state'], body['files']), ('empty', []))
        self.assertEqual(body['detail'], 'This workstream has not changed any files yet.')
        self.assertEqual(body['head_sha'], _git(self.repo, 'rev-parse', 'main'))

    def test_a_branch_that_is_not_there_yet_says_so(self):
        self.point_at(base_branch='runner/not-made-yet')
        body = self.changes().json()
        self.assertEqual((body['state'], body['files'], body['head_sha']), ('unavailable', [], ''))
        self.assertIn('runner/not-made-yet', body['detail'])
        self.assertIn('first ticket', body['detail'])
        self.assertEqual(self.patch_of('app/pricing.py').status_code, 502)

    def test_a_missing_branch_to_ship_into_says_which(self):
        self.point_at(target_branch='release/9')
        body = self.changes().json()
        self.assertEqual(body['state'], 'unavailable')
        self.assertIn('release/9', body['detail'])

    def test_another_branch_to_ship_into_is_the_base(self):
        _git(self.repo, 'branch', 'develop', WORK)
        self.point_at(target_branch='develop')
        body = self.changes().json()
        self.assertEqual((body['base_ref'], body['state']), ('develop', 'empty'))

    def test_a_shipped_workstream_says_shipped_not_empty(self):
        self.point_at(merge_state=RunSession.MergeState.SHIPPED)
        body = self.changes().json()
        self.assertEqual((body['state'], body['files']), ('shipped', []))
        self.assertIn('already merged into main', body['detail'])

    def test_a_folder_that_is_gone_is_a_sentence(self):
        shutil.rmtree(self.repo)
        r = self.changes()
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()['state'], 'unavailable')
        self.assertIn('could not read this project', r.json()['detail'])

    def test_more_files_than_the_pane_lists_are_counted_and_flagged(self):
        _git(self.repo, 'stash', '-q', '-u')
        _git(self.repo, 'checkout', '-q', '-b', 'runner/many', 'main')
        for n in range(305):
            (self.repo / f'f{n:03d}.txt').write_text('x\n')
        _git(self.repo, 'add', '-A')
        _git(self.repo, 'commit', '-q', '-m', 'many')
        _git(self.repo, 'checkout', '-q', 'main')
        self.point_at(base_branch='runner/many')
        body = self.changes().json()
        self.assertEqual(
            (len(body['files']), body['files_truncated'], body['additions'], body['files_total']),
            (300, True, 305, 305),
        )

    def test_the_folder_is_byte_for_byte_what_it_was(self):
        before = _snapshot(self.repo)
        status, branch = (
            _git(self.repo, 'status', '--porcelain'),
            _git(self.repo, 'branch', '--show-current'),
        )
        self.changes()
        for path in (
            'app/pricing.py',
            'gone.txt',
            'huge.txt',
            'logo.bin',
            'app/new_name.py',
            'nope',
        ):
            self.patch_of(path)
        self.point_at(base_branch='runner/not-made-yet')
        self.changes()
        self.assertEqual(_snapshot(self.repo), before)
        self.assertEqual(_git(self.repo, 'status', '--porcelain'), status)
        self.assertEqual(_git(self.repo, 'branch', '--show-current'), branch)
        self.assertEqual((self.repo / 'app' / 'pricing.py').read_text(), UNCOMMITTED)


@tag('desktop')
class NotHereKeepsHostedsAnswer(TestCase):
    def test_a_local_project_with_no_folder_here_is_still_told_to_connect_github(self):
        user = User.objects.create_user('twin@example.com', password='x')
        project = mkproject(owner=user, name='Twin', execution_mode='local', github_repo='')
        stream = RunSession.objects.create(
            owner=user, project=project, name='S', auto_close=False, base_branch='runner/stream-1'
        )
        client = Client()
        client.force_login(user)
        with patch('devtools.box_rpc.call', side_effect=AssertionError('never asked')):
            body = client.get(
                f'/api/devtools/streams/{stream.id}/changes/', {'project_id': project.id}
            ).json()
        self.assertEqual(body['state'], 'unavailable')
        self.assertEqual(
            body['detail'],
            'No GitHub repository is connected to this project, so there is nothing to '
            'compare. Connect one in project settings.',
        )
