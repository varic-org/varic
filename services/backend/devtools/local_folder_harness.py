"""A project on this computer whose folder is a REAL git repository with a workstream's
branch in it: the fixture every suite that reads a workstream's changes from the folder
shares (the Changes pane, a chat Review).

`main` has one commit and then moves on; the workstream's branch (`WORK`) changes, adds,
renames and removes files and is NOT what the folder has checked out; and the person has
an uncommitted edit (`UNCOMMITTED`) that must never be in any answer.

Not a `test_*` module, so Django's discovery never collects it, and `_Folder` carries no
test of its own.
"""

import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import Client, TestCase

from . import local_box
from .factories import mkproject
from .models import RunSession

WORK = 'runner/feat/checkout-s1'
UNCOMMITTED = 'TAX = 99  # typed by the person, never committed\n'
HUGE_LINES = 60_000


def _git(cwd, *args):
    env = {**os.environ, 'GIT_CONFIG_GLOBAL': '/dev/null', 'GIT_CONFIG_NOSYSTEM': '1'}
    done = subprocess.run(
        ['git', '-c', 'user.name=t', '-c', 'user.email=t@t', *args],
        cwd=cwd,
        env=env,
        check=True,
        capture_output=True,
    )
    return done.stdout.decode().strip()


class _Folder(TestCase):
    def setUp(self):
        cache.clear()
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix='changes-'))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        home = Path(self.tmp, 'home')
        home.mkdir()
        env = patch.dict(os.environ, {'HOME': str(home)})
        env.start()
        self.addCleanup(env.stop)
        self.repo = repo = Path(self.tmp, 'repo')
        (repo / 'app').mkdir(parents=True)
        (repo / 'app' / 'pricing.py').write_text('PRICE = 1\nTAX = 2\nFEE = 3\n')
        (repo / 'app' / 'old_name.py').write_text(''.join(f'line {n}\n' for n in range(40)))
        (repo / 'gone.txt').write_text('going\naway\n')
        (repo / 'logo.bin').write_bytes(bytes(range(256)) * 4)
        _git(repo, 'init', '-q', '-b', 'main')
        _git(repo, 'add', '-A')
        _git(repo, 'commit', '-q', '-m', 'first')

        # The workstream's branch, as the runner leaves it: commits on a branch the folder
        # is NOT checked out on.
        _git(repo, 'checkout', '-q', '-b', WORK)
        (repo / 'app' / 'pricing.py').write_text('PRICE = 1\nTAX = 5\nFEE = 3\nTIP = 4\n')
        (repo / 'app' / 'new.py').write_text('NEW = True\n')
        _git(repo, 'mv', 'app/old_name.py', 'app/new_name.py')
        _git(repo, 'rm', '-q', 'gone.txt')
        (repo / 'logo.bin').write_bytes(bytes(reversed(range(256))) * 4)
        (repo / 'huge.txt').write_text(''.join(f'row {n:07d}\n' for n in range(HUGE_LINES)))
        _git(repo, 'add', '-A')
        _git(repo, 'commit', '-q', '-m', 'the work')
        self.work_sha = _git(repo, 'rev-parse', 'HEAD')

        # main moves on after the branch left it: three-dot must not show this as removed.
        _git(repo, 'checkout', '-q', 'main')
        (repo / 'later_on_main.txt').write_text('landed on main afterwards\n')
        _git(repo, 'add', '-A')
        _git(repo, 'commit', '-q', '-m', 'main moved')
        # And the person is in the middle of something.
        (repo / 'app' / 'pricing.py').write_text(UNCOMMITTED)
        (repo / 'scratch.txt').write_text('untracked\n')

        self.user = User.objects.create_user('owner@example.com', password='x')
        self.project = mkproject(
            owner=self.user, name='Mine', execution_mode='local', default_branch='main'
        )
        local_box.attach(self.project, str(repo))
        self.stream = RunSession.objects.create(
            owner=self.user,
            project=self.project,
            name='S',
            auto_close=False,
            status=RunSession.Status.ACTIVE,
            base_branch=WORK,
        )
        self.client = Client()
        self.client.force_login(self.user)

    def changes(self):
        return self.client.get(
            f'/api/devtools/streams/{self.stream.id}/changes/', {'project_id': self.project.id}
        )

    def patch_of(self, path, **params):
        params = {'project_id': self.project.id, 'path': path, **params}
        return self.client.get(f'/api/devtools/streams/{self.stream.id}/changes/file/', params)

    def point_at(self, **fields):
        RunSession.objects.filter(pk=self.stream.pk).update(**fields)
