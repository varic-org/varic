"""The extension resolver reads the project's code on its box, never a clone on Varic (PR14).

DB-GATED: Django TestCases needing the Postgres `db` host.
Run: infra/scripts/backend_tests.sh devtools.tests.test_extension_resolve_box

The box is `test_chat_box_tools.FakeBox`: the REAL `host_agent.executor` over the fake Redis,
answering against a real git checkout whose `origin` holds `main` and `feature`.

Pinned:
  * a build resolves against the box: `sync` the branch, then grep/read/list_dir/exists;
  * a branch origin does not have is refused with its name, not substituted by the default;
  * a box with no channel, or no box at all, fails the build with a named sentence;
  * a search the box cut short is reported as a blind spot, so no count reads as exact.
"""

import shutil
import tempfile
from pathlib import Path
from unittest import mock

from django.contrib.auth.models import User
from django.test import TestCase

from host_agent import executor_git

from .. import box_rpc
from ..extension.resolve import ResolverUnavailable, repo_tools_for
from ..factories import attach_box, mkproject
from . import test_box_rpc as rpc
from .test_chat_box_tools import FakeBox, _git


class ResolveOnTheBoxTest(TestCase):
    def setUp(self):
        owner = User.objects.create_user('res-owner', password='x')
        self.project = mkproject(owner=owner, name='shop', github_repo='o/shop')
        self.redis = rpc.FakeRedis()
        box_rpc._client = self.redis
        self.addCleanup(setattr, box_rpc, '_client', None)
        self.ws = tempfile.mkdtemp(prefix='box-ws-')
        self.addCleanup(shutil.rmtree, self.ws, ignore_errors=True)
        origin = Path(self.ws, 'origin')
        (origin / 'src').mkdir(parents=True)
        (origin / 'src' / 'Price.tsx').write_text('export const label = "Total price"\n')
        (origin / 'src' / 'Rows.tsx').write_text('row\n' * 60)
        _git(origin, 'init', '-q', '-b', 'main')
        _git(origin, 'add', '-A')
        _git(origin, 'commit', '-q', '-m', 'main')
        _git(origin, 'checkout', '-q', '-b', 'feature')
        (origin / 'src' / 'Banner.tsx').write_text('export const banner = "Spring sale"\n')
        _git(origin, 'add', '-A')
        _git(origin, 'commit', '-q', '-m', 'feature')
        _git(origin, 'checkout', '-q', 'main')
        ref = Path(self.ws, 'projects', str(self.project.id), 'ref')
        ref.parent.mkdir(parents=True)
        _git(self.ws, 'clone', '-q', str(origin), str(ref))
        patcher = mock.patch.object(executor_git, 'SYNC_PROTOCOLS', ('file',))
        patcher.start()
        self.addCleanup(patcher.stop)

    def _box_up(self):
        box = attach_box(self.project, name='hetzner-1')
        fake = FakeBox(self.redis, box.id, self.ws, self.project.id)
        self.addCleanup(fake.close)
        return fake

    def test_a_build_resolves_against_the_box(self):
        fake = self._box_up()
        repo = repo_tools_for(self.project, branch='feature')
        hits = repo.grep(r'Spring\s+sale')
        self.assertEqual([(h.path, h.line) for h in hits], [('src/Banner.tsx', 1)])
        self.assertEqual(repo.read_file('src/Banner.tsx'), '1\texport const banner = "Spring sale"')
        self.assertEqual(repo.list_dir('src'), ['Banner.tsx', 'Price.tsx', 'Rows.tsx'])
        self.assertTrue(repo.exists('src/Price.tsx'))
        self.assertFalse(repo.exists('src/Nope.tsx'))
        with self.assertRaises(FileNotFoundError):
            repo.read_file('src/Nope.tsx')
        self.assertEqual(fake.ops[0], 'sync')

    def test_a_search_the_box_cut_short_is_a_blind_spot(self):
        self._box_up()
        repo = repo_tools_for(self.project)
        repo.grep('Total price')
        self.assertEqual(repo.unreadable_files(), [])
        self.assertEqual(len(repo.grep('row')), 50)
        gaps = repo.unreadable_files()
        self.assertEqual(len(gaps), 1)
        self.assertIn('[truncated]', gaps[0])

    def test_the_project_default_is_synced_when_no_branch_is_asked_for(self):
        self._box_up()
        repo_tools_for(self.project, branch='feature')
        repo = repo_tools_for(self.project)
        self.assertFalse(repo.exists('src/Banner.tsx'))
        self.assertTrue(repo.exists('src/Price.tsx'))

    def test_a_missing_branch_is_refused_not_substituted(self):
        fake = self._box_up()
        with self.assertRaises(ResolverUnavailable) as caught:
            repo_tools_for(self.project, branch='release/9')
        self.assertIn('“release/9” does not exist', str(caught.exception))
        self.assertIn('Nothing was searched', str(caught.exception))
        self.assertEqual(fake.ops, ['sync'])

    def test_an_offline_box_is_a_named_failure(self):
        attach_box(self.project, name='hetzner-1')
        with self.assertRaises(ResolverUnavailable) as caught:
            repo_tools_for(self.project, branch='feature')
        self.assertTrue(str(caught.exception).startswith('Worker offline:'), caught.exception)
        self.assertIn('hetzner-1', str(caught.exception))

    def test_a_project_without_a_box_is_a_named_failure(self):
        with self.assertRaises(ResolverUnavailable) as caught:
            repo_tools_for(self.project)
        self.assertIn('No worker is connected to this project', str(caught.exception))
