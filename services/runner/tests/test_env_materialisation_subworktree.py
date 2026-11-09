"""The unstage guard's name set must survive the per-ticket sub-worktree copies.

Split out of `test_env_materialisation.py` (578 lines, over the ceiling). The copy itself
lives in `test_env_materialisation_local.py`; this module owns only the lifetime of
`_MATERIALISED_ENV_FILES` — the set that decides whether a materialised secret is still
recognised as runner-injected when the unstage guard runs after the whole ticket loop.

Run:
    cd services && python3 -m unittest runner.tests.test_env_materialisation_subworktree
"""

import os
import shutil
import subprocess
import tempfile
import unittest
from io import StringIO
from unittest.mock import patch

from runner import main
from runner.main import (
    _MATERIALISED_ENV_FILES,
    _materialise_local_env_files,
)


class MaterialisedNamesSurviveASubWorktreeTest(unittest.TestCase):
    """The unstage guard's name set must survive the per-ticket sub-worktree copies.

    Reported on PR #451, and the coupling was introduced by an earlier fix in the same
    session: `_MATERIALISED_ENV_FILES.clear()` ran at the top of EVERY
    `_materialise_local_env_files` call, and a name is only re-added on a SUCCESSFUL
    `copy2`. A run copies `.env.local` into the run worktree, then calls the same function
    again for each ticket's sub-worktree — so one incidental OSError there emptied the set
    while the parent worktree still held the secret file. `_unstage_injected_artifacts`
    runs once after the whole ticket loop, so it would no longer recognise it, and an
    agent's `git add -f .env.local` in the parent could reach the push.

    The set is now cleared once per CLAIM (`_run_cell`), which is the scope that was
    actually wanted: names must not leak between runs, and must not be lost within one.
    """

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        _MATERIALISED_ENV_FILES.clear()
        self.addCleanup(_MATERIALISED_ENV_FILES.clear)

    def _repo(self, name, files=()):
        root = os.path.join(self.tmp, name)
        os.makedirs(os.path.join(root, '.git', 'info'), exist_ok=True)
        subprocess.run(['git', 'init', '-q'], cwd=root, check=True)
        with open(os.path.join(root, '.gitignore'), 'w') as f:
            f.write('.env.local\n')
        for fn, body in files:
            with open(os.path.join(root, fn), 'w') as f:
                f.write(body)
        return root

    def test_a_failed_sub_worktree_copy_does_not_forget_the_parent(self):
        """THE REGRESSION. With the clear inside the function this set comes back empty."""
        src = self._repo('src', [('.env.local', 'SECRET=1\n')])
        parent = self._repo('parent')
        self.assertEqual(_materialise_local_env_files(src, parent), ['.env.local'])
        self.assertIn('.env.local', _MATERIALISED_ENV_FILES)

        # The sub-worktree copy fails FOR REAL. A directory at the destination is not
        # enough — `copy2` treats that as "copy INTO" and succeeds, which is how the
        # first version of this test passed against the bug it was written for. An
        # unwritable destination raises PermissionError, which is what `continue` skips
        # the re-add on.
        sub = self._repo('sub')
        os.chmod(sub, 0o500)
        self.addCleanup(os.chmod, sub, 0o700)
        with patch('sys.stdout', new=StringIO()):
            copied = _materialise_local_env_files(parent, sub)
        self.assertEqual(copied, [], 'the copy was supposed to fail')

        self.assertIn(
            '.env.local',
            _MATERIALISED_ENV_FILES,
            'the parent worktree still holds the secret, but the unstage guard '
            'has forgotten its name',
        )

    def test_a_new_claim_starts_from_nothing(self):
        """The other half — the reason the clear existed at all. A name from an earlier
        run must not make the guard reset an unrelated path in a different project."""
        # ASSERT THE WIRING. The first version called `.clear()` itself and then checked
        # the set was empty — a test that `set.clear()` works, which would stay green with
        # the line deleted from `_run_cell` and the cross-claim secret-name leak restored.
        # (PR #451 review 2)
        import inspect

        src = inspect.getsource(main._run_cell)
        self.assertIn(
            '_MATERIALISED_ENV_FILES.clear()',
            src,
            '_run_cell no longer clears the materialised-env names, so a name '
            'from an earlier claim keeps the unstage guard resetting that path '
            'in a different project',
        )
        # And it must NOT have crept back into the per-worktree function, which is what
        # dropped names the parent worktree still held.
        self.assertNotIn(
            '_MATERIALISED_ENV_FILES.clear()', inspect.getsource(main._materialise_local_env_files)
        )


if __name__ == '__main__':
    unittest.main()
