"""The CLOUD half: a server clone has no user checkout, so the app's env rides the CLAIM.

Split out of `test_env_materialisation.py` (578 lines, over the ceiling). The LOCAL copy is
in `test_env_materialisation_local.py`; this module owns `_write_claim_app_env` — what it
writes, what it REFUSES to write, and the two ways a written secret is kept uncommittable.

Run:
    cd services && python3 -m unittest runner.tests.test_env_materialisation_claim
"""

import os
import shutil
import subprocess
import tempfile
import unittest
from io import StringIO
from unittest.mock import patch

from runner.main import (
    _MATERIALISED_ENV_FILES,
    _write_claim_app_env,
)


class ClaimAppEnvReachesACloudRunTest(unittest.TestCase):
    """A CLOUD run can authenticate: the project's env rides the claim and is written.

    The other half of the 2026-08-16 dogfooding failure. A local run copies the user's own
    repo-root env files into the worktree; a cloud run has no checkout to copy from, and
    `app_env` reached PREVIEW only. So a project could configure its credentials, watch the
    preview work, and have every run fail to authenticate with nothing saying why — the
    "confidently wrong" class `BUILDING_SMART_FEATURES.md` exists to prevent.
    """

    def setUp(self):
        # A REAL git repo: the writer refuses to write a secret it cannot first make
        # uncommittable, so a bare temp dir is (correctly) refused.
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        subprocess.run(['git', 'init', '-q'], cwd=self.tmp, check=True)
        _MATERIALISED_ENV_FILES.clear()
        self.addCleanup(_MATERIALISED_ENV_FILES.clear)

    def _read(self):
        with open(os.path.join(self.tmp, '.env')) as f:
            return f.read()

    def test_the_vars_are_written_and_the_names_are_logged(self):
        out = StringIO()
        with patch('sys.stdout', new=out):
            names = _write_claim_app_env(
                self.tmp, {'FIREBASE_KEY': 'abc123', 'API_URL': 'https://x'}
            )
        self.assertEqual(names, ['API_URL', 'FIREBASE_KEY'])
        body = self._read()
        # Quoted: values are escaped now, so a PEM or JSON credential stays ONE entry.
        self.assertIn('FIREBASE_KEY="abc123"', body)
        self.assertIn('API_URL="https://x"', body)
        # Names in the log, values NEVER — a human debugging a failed run needs to know WHICH
        # variable was missing; nothing needs its value in a log we collect.
        printed = out.getvalue()
        self.assertIn('FIREBASE_KEY', printed)
        self.assertNotIn('abc123', printed)

    def test_a_tracked_env_from_the_branch_is_never_overwritten(self):
        """The branch's own `.env` is branch CONTENT — the run must build what the branch
        says. The claim's vars are appended under a marked block instead."""
        with open(os.path.join(self.tmp, '.env'), 'w') as f:
            f.write('FROM_THE_BRANCH=1\n')
        with patch('sys.stdout', new=StringIO()):
            _write_claim_app_env(self.tmp, {'FROM_THE_CLAIM': '2'})
        body = self._read()
        self.assertIn('FROM_THE_BRANCH=1', body, "the branch's own env was clobbered")
        self.assertIn('FROM_THE_CLAIM="2"', body)
        self.assertIn('varic: project env', body, 'the two halves are not distinguishable')

    def test_it_joins_the_unstage_guard(self):
        """A written `.env` is a runner-injected artifact like any other — `git add -f .env`
        must not carry a customer's secrets into the PR."""
        with patch('sys.stdout', new=StringIO()):
            _write_claim_app_env(self.tmp, {'K': 'v'})
        self.assertIn('.env', _MATERIALISED_ENV_FILES)

    def test_an_empty_claim_writes_nothing(self):
        """The ordinary case — most projects configure none. No file, no log line."""
        with patch('sys.stdout', new=StringIO()):
            self.assertEqual(_write_claim_app_env(self.tmp, {}), [])
        self.assertFalse(os.path.exists(os.path.join(self.tmp, '.env')))

    def test_it_REFUSES_to_write_when_it_cannot_make_the_file_uncommittable(self):
        """THE SECURITY PROPERTY, and the one the first version of this code did not have.

        `app_env` is real secret material — encrypted at rest, write-only in the UI. The
        original `_write_claim_app_env` wrote it with no exclude pin, `.env` absent from
        `_RUNNER_INJECTED_PATTERNS`, and its only registration a name in a set the unstage
        guard consults AFTER the ticket loop. `git add -A` runs INSIDE that loop, so on any
        repo whose .gitignore does not list `.env` the customer's live credentials were
        committed and pushed — and `git reset HEAD` cannot unmake a commit.

        So the pin goes first and the write is conditional on it. A run that cannot
        authenticate is recoverable; a committed credential is not.
        """
        not_a_repo = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, not_a_repo, ignore_errors=True)
        out = StringIO()
        with patch('sys.stdout', new=out):
            names = _write_claim_app_env(not_a_repo, {'SECRET': 'do-not-write-me'})
        self.assertEqual(names, [], 'a secret was written where it could be committed')
        self.assertFalse(os.path.exists(os.path.join(not_a_repo, '.env')))
        self.assertIn('Refusing', out.getvalue())
        self.assertNotIn('do-not-write-me', out.getvalue())

    def test_the_written_file_is_pinned_in_the_worktree_exclude(self):
        with patch('sys.stdout', new=StringIO()):
            _write_claim_app_env(self.tmp, {'K': 'v'})
        ignored = subprocess.run(['git', '-C', self.tmp, 'check-ignore', '-q', '--', '.env'])
        self.assertEqual(ignored.returncode, 0, '.env is committable in this worktree')

    def test_a_pem_shaped_value_survives_as_ONE_entry(self):
        """Raw interpolation broke on the shapes projects actually configure: a PEM or
        service-account JSON with literal newlines produced a file whose second line was
        `-----BEGIN PRIVATE KEY-----`, which every dotenv parser reads as a malformed entry
        — and the build then failed for a reason no log explained."""
        pem = '-----BEGIN PRIVATE KEY-----\nMIIabc\n-----END PRIVATE KEY-----\n'
        with patch('sys.stdout', new=StringIO()):
            _write_claim_app_env(self.tmp, {'FIREBASE_PRIVATE_KEY': pem})
        body = self._read()
        entries = [ln for ln in body.splitlines() if ln and not ln.startswith('#')]
        self.assertEqual(len(entries), 1, f'the PEM broke into {len(entries)} lines: {entries}')
        self.assertTrue(entries[0].startswith('FIREBASE_PRIVATE_KEY="'))
        self.assertIn('\\n', entries[0], 'newlines were not escaped')

    def test_quotes_and_backslashes_are_escaped(self):
        with patch('sys.stdout', new=StringIO()):
            _write_claim_app_env(self.tmp, {'K': 'say "hi" \\ bye'})
        entry = [ln for ln in self._read().splitlines() if ln.startswith('K=')][0]
        self.assertEqual(entry, 'K="say \\"hi\\" \\\\ bye"')

    def test_a_non_string_value_does_not_raise(self):
        """The claim is JSON, so a numeric or boolean env would otherwise blow up mid-write."""
        with patch('sys.stdout', new=StringIO()):
            names = _write_claim_app_env(self.tmp, {'PORT': 8080, 'DEBUG': False})
        self.assertEqual(names, ['DEBUG', 'PORT'])
        self.assertIn('PORT="8080"', self._read())

    def test_it_REFUSES_when_the_repo_TRACKS_dot_env(self):
        """`.git/info/exclude` is INERT for a tracked path.

        The first guard asked whether an exclude line could be WRITTEN — it always can — so
        it passed, and then appended live credentials into a tracked file that `git add -A`
        stages and the next commit bakes in and pushes. The safety property is not "did we
        write an exclude", it is "is this path uncommittable now". (PR #451 review 3)
        """
        env = os.path.join(self.tmp, '.env')
        with open(env, 'w') as f:
            f.write('FROM_THE_BRANCH=1\n')
        subprocess.run(['git', '-C', self.tmp, 'add', '-f', '.env'], check=True)
        subprocess.run(
            [
                'git',
                '-C',
                self.tmp,
                '-c',
                'user.email=t@t',
                '-c',
                'user.name=t',
                'commit',
                '-qm',
                'track it',
            ],
            check=True,
        )

        out = StringIO()
        with patch('sys.stdout', new=out):
            names = _write_claim_app_env(self.tmp, {'SECRET': 'do-not-commit-me'})

        self.assertEqual(names, [], 'a secret was written into a TRACKED file')
        with open(env) as f:
            body = f.read()
        self.assertNotIn('do-not-commit-me', body)
        self.assertEqual(body, 'FROM_THE_BRANCH=1\n', "the branch's own .env was modified")
        self.assertIn('TRACKED', out.getvalue())
        self.assertNotIn('do-not-commit-me', out.getvalue())

    def test_it_REFUSES_when_the_EXCLUDE_PIN_DOES_NOT_TAKE(self):
        """THE THIRD REFUSAL GUARD — `if not _path_is_git_ignored(...)`, untested until now.

        The other two guards cover "the path is TRACKED" and "the write raised". This is the
        middle case and the one the guard was actually rewritten for: the pin is WRITTEN and
        still does not make the file uncommittable. A repo's own `.gitignore` outranks
        `.git/info/exclude` in git's precedence order, so a NEGATION there — `!.env`, a
        shape real repos carry next to `*.env`/`.env.*` rules — leaves `.env` committable no
        matter what we appended. The old guard asked "could an exclude line be written"
        (always yes) and then wrote live credentials into a file `git add -A` stages.

        The property is not "we tried to make it uncommittable", it is "it IS uncommittable
        now" — so with the pin in place and ineffective, nothing may be written.
        """
        with open(os.path.join(self.tmp, '.gitignore'), 'w') as f:
            f.write('*.env\n!.env\n')  # the negation outranks .git/info/exclude
        # Precondition: this is genuinely the guard-(b) shape and not guard (a).
        self.assertNotEqual(
            0,
            subprocess.run(
                ['git', '-C', self.tmp, 'ls-files', '--error-unmatch', '--', '.env'],
                capture_output=True,
            ).returncode,
            '.env is TRACKED here — this fixture is exercising the wrong guard',
        )

        out = StringIO()
        with patch('sys.stdout', new=out):
            names = _write_claim_app_env(self.tmp, {'SECRET': 'do-not-write-me'})

        printed = out.getvalue()
        # The pin WAS attempted — otherwise this test would pass for the wrong reason
        # (a run that never tried is not what the guard is defending against).
        with open(os.path.join(self.tmp, '.git', 'info', 'exclude')) as f:
            self.assertIn('/.env', f.read(), 'the exclude pin was never written at all')
        # …and it did not take.
        self.assertNotEqual(
            0,
            subprocess.run(
                ['git', '-C', self.tmp, 'check-ignore', '-q', '--', '.env'], capture_output=True
            ).returncode,
            'the fixture no longer reproduces an ineffective pin',
        )

        self.assertEqual(names, [], 'a secret was written where it stays committable')
        self.assertFalse(
            os.path.exists(os.path.join(self.tmp, '.env')),
            'the secret file was written even though `.env` is committable '
            'here — `git add -A` would stage it and the next commit push it',
        )
        self.assertIn('Refusing', printed)
        self.assertIn('uncommittable', printed)
        self.assertNotIn('do-not-write-me', printed)
        self.assertNotIn(
            '.env',
            _MATERIALISED_ENV_FILES,
            'a file that was never written was registered with the unstage guard',
        )

    def test_the_secret_file_is_not_world_readable(self):
        with patch('sys.stdout', new=StringIO()):
            _write_claim_app_env(self.tmp, {'K': 'v'})
        mode = os.stat(os.path.join(self.tmp, '.env')).st_mode & 0o777
        self.assertEqual(mode, 0o600, f'secret file mode is {oct(mode)}')


if __name__ == '__main__':
    unittest.main()
