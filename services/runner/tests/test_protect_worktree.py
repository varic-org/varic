import os
import shutil
import subprocess
import tempfile
import unittest

from runner.main import _RUNNER_INJECTED_PATTERNS, _protect_worktree


def _git(cwd, *args):
    return subprocess.run(['git', '-C', cwd, *args], capture_output=True, text=True)


class TestProtectWorktree(unittest.TestCase):
    """Empirically proves the invariant: git add -A in a worktree can never stage a
    file the runner injected, regardless of the repo's own .gitignore."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.repo = os.path.join(self.tmp, 'repo')
        os.makedirs(self.repo)
        _git(self.repo, 'init', '-q')
        _git(self.repo, 'config', 'user.email', 't@t.t')
        _git(self.repo, 'config', 'user.name', 't')
        with open(os.path.join(self.repo, 'README.md'), 'w') as f:
            f.write('x')
        _git(self.repo, 'add', '-A')
        _git(self.repo, 'commit', '-q', '-m', 'init')
        # A linked worktree, exactly as the runner creates one.
        self.wt = os.path.join(self.tmp, 'wt')
        _git(self.repo, 'worktree', 'add', '-q', self.wt, 'HEAD')

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _write(self, relpath, content='x'):
        full = os.path.join(self.wt, relpath)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, 'w') as f:
            f.write(content)

    def test_git_add_all_never_stages_injected_files(self):
        # The core security property: the worker's `git add -A` must not stage anything
        # the runner injected, but MUST still stage legitimate work.
        _protect_worktree(self.wt)
        self._write('CODEBASE_RULEBOOK.md')
        self._write('.varic-askpass.sh')
        self._write('frontend/node_modules/pkg/index.js')
        self._write('src/feature.py')  # legitimate work — must NOT be over-excluded

        _git(self.wt, 'add', '-A')
        staged = _git(self.wt, 'diff', '--cached', '--name-only').stdout

        self.assertNotIn('CODEBASE_RULEBOOK.md', staged)
        self.assertNotIn('.varic-askpass.sh', staged)
        self.assertNotIn('node_modules', staged)
        self.assertIn('src/feature.py', staged)  # real work still committed

    def test_every_pattern_is_valid_gitignore(self):
        """DERIVED FROM THE CONSTANT, not from a hand-copied list.

        This test used to assert three hardcoded paths. `.env` was added to
        `_RUNNER_INJECTED_PATTERNS` and never appeared here, so when the token was written
        as `./.env` — which is INVALID gitignore, git looks for a directory literally
        named `.` — the pattern silently stopped excluding anything and every suite in the
        repo stayed green. A security regression, caught by a human reading the diff.

        Deriving the cases from the constant is what makes that class self-detecting: any
        future token that git does not honour turns this red the moment it is added."""
        _protect_worktree(self.wt)
        self.assertTrue(_RUNNER_INJECTED_PATTERNS, 'no patterns to check')

        # THE ANCHOR IS PINNED HERE, not read off the token. The loop below grades each
        # pattern against ITS OWN spelling (`anchored = pat.startswith('/')`), so reverting
        # `/.env` to the over-broad bare `.env` simply got graded against the bare-token
        # rule and passed — the historical failure this file is named for stayed green.
        # An expectation derived from the value under test cannot detect that value being
        # wrong. This states the requirement independently. (PR #451 review 6)
        must_be_root_anchored = {'.env'}
        by_name = {p.strip('/').rstrip('/'): p for p in _RUNNER_INJECTED_PATTERNS}
        for name in must_be_root_anchored:
            self.assertIn(name, by_name, f'{name} is no longer in the pattern list')
            self.assertTrue(
                by_name[name].startswith('/'),
                f'{by_name[name]!r} must be ROOT-ANCHORED: a bare token is basename-matched '
                f"at every depth and excludes the customer's own nested {name} from their "
                'own commit',
            )
        for pat in _RUNNER_INJECTED_PATTERNS:
            anchored = pat.startswith('/')
            name = pat.strip('/')
            # A trailing-slash pattern matches directories only, so probe a file inside it.
            # The no-slash `node_modules` twin names the same path, which by then exists as
            # a directory — probe inside that too rather than trying to open a dir as a file.
            rel = f'{name}/a.js' if pat.endswith('/') else name
            if os.path.isdir(os.path.join(self.wt, rel)):
                rel = f'{rel}/a.js'
            self._write(rel)
            r = _git(self.wt, 'check-ignore', rel)
            self.assertEqual(
                r.returncode,
                0,
                f'pattern {pat!r} does not actually ignore {rel!r} — invalid gitignore?',
            )

            # ROOT-ANCHORED MEANS ROOT-ANCHORED. The other half of the same bug: a bare
            # token is basename-matched at EVERY depth, so it swallowed the customer's own
            # nested file. Whichever way the anchor is wrong, one of these two assertions
            # now fails.
            nested = f'customer/pkg/{rel}'
            self._write(nested)
            r2 = _git(self.wt, 'check-ignore', nested)
            if anchored:
                self.assertNotEqual(
                    r2.returncode,
                    0,
                    f"root-anchored {pat!r} wrongly ignores the customer's {nested!r}",
                )
            else:
                self.assertEqual(
                    r2.returncode,
                    0,
                    f'{pat!r} is meant to match at any depth but missed {nested!r}',
                )

    def test_claim_env_pin_does_not_swallow_a_customers_nested_env(self):
        """`_write_claim_app_env` writes its OWN exclude line, and it wrote the bare token
        `.env` long after the list token was root-anchored to `/.env` — the identical-twin
        miss, fifth round. A bare `.env` excludes `services/api/.env` from the customer's
        own commit, which is their file, not ours. (PR #451 review 5)"""
        from runner.main import _write_claim_app_env

        _protect_worktree(self.wt)
        wrote = _write_claim_app_env(self.wt, {'API_KEY': 'shhh'})
        self.assertEqual(wrote, ['API_KEY'])

        # ours: excluded, and never world-readable
        self.assertEqual(_git(self.wt, 'check-ignore', '.env').returncode, 0)
        self.assertEqual(os.stat(os.path.join(self.wt, '.env')).st_mode & 0o777, 0o600)

        # theirs: untouched, and still committable
        self._write('services/api/.env', 'THEIRS=1')
        self.assertNotEqual(
            _git(self.wt, 'check-ignore', 'services/api/.env').returncode,
            0,
            "the claim-env pin excluded the customer's own nested .env",
        )
        _git(self.wt, 'add', '-A')
        staged = _git(self.wt, 'diff', '--cached', '--name-only').stdout
        self.assertIn('services/api/.env', staged)
        self.assertNotIn('\n.env', '\n' + staged)

    def test_a_DEVELOPERS_own_env_line_is_NEVER_deleted(self):
        """`.git/info/exclude` is the developer's private per-clone ignore file, and a bare
        `.env` is one of the commonest things a person puts in it. The first version of the
        supersede cleanup deleted by exact string anywhere in the file — so in
        VARIC_LOCAL_REPO mode (the runner operating a real checkout in place) it removed
        THEIR line, added a root-anchored one matching nothing nested, and un-ignored every
        services/api/.env in their clone for good. (PR #451 review 6)"""
        from runner.main import _append_worktree_excludes

        common = _git(self.wt, 'rev-parse', '--git-common-dir').stdout.strip()
        if not os.path.isabs(common):
            common = os.path.normpath(os.path.join(self.wt, common))
        exclude_path = os.path.join(common, 'info', 'exclude')
        os.makedirs(os.path.dirname(exclude_path), exist_ok=True)
        with open(exclude_path, 'a') as f:
            f.write('\n# my own ignores\n.env\n')

        # our own stale line, in our own region, alongside it
        _append_worktree_excludes(self.wt, ['.env'], 'varic: an old runner token')
        _protect_worktree(self.wt)

        with open(exclude_path) as f:
            lines = f.read().splitlines()
        self.assertIn('.env', lines, "the developer's own exclude line was deleted")
        self.assertEqual(lines.count('.env'), 1, 'our stale line was not swept')
        # and theirs still does its job
        self._write('services/api/.env', 'THEIRS=1')
        self.assertEqual(
            _git(self.wt, 'check-ignore', 'services/api/.env').returncode,
            0,
            "the developer's nested .env stopped being ignored",
        )

    def test_a_developers_APPENDED_env_survives__the_realistic_shape(self):
        """`echo .env >> .git/info/exclude` — no leading blank line, no comment of their
        own, straight onto the end of the file after our block.

        The previous test wrote the developer's line as `\n# my own ignores\n.env\n`,
        giving it BOTH a blank line and a foreign comment to sit behind, so it passed while
        the shape people actually produce still lost the line: our region had no terminator,
        so `ours` stayed true to EOF. A test whose fixture is gentler than reality is the
        same lie as no test. (PR #451 review 7)"""
        _protect_worktree(self.wt)
        common = _git(self.wt, 'rev-parse', '--git-common-dir').stdout.strip()
        if not os.path.isabs(common):
            common = os.path.normpath(os.path.join(self.wt, common))
        exclude_path = os.path.join(common, 'info', 'exclude')
        with open(exclude_path, 'a') as f:
            f.write('.env\n')  # exactly what `echo >>` produces

        _protect_worktree(self.wt)  # the next run

        with open(exclude_path) as f:
            lines = f.read().splitlines()
        self.assertIn('.env', lines, "the developer's appended .env was deleted")
        self._write('services/api/.env', 'THEIRS=1')
        self.assertEqual(
            _git(self.wt, 'check-ignore', 'services/api/.env').returncode,
            0,
            "the developer's nested .env stopped being ignored",
        )

    def test_a_LEGACY_block_with_no_terminator_never_eats_the_last_line(self):
        """The migration case: a clone whose exclude file was written BEFORE the end marker
        existed. There is no way to tell our stale token from an identical line someone
        appended after it, so the final line of such a file is never swept — we would rather
        leave one inert token of ours than delete a stranger's safety line.

        Sabotage `i not in unterminated_tail` and this goes red. (PR #451 review 7)"""
        common = _git(self.wt, 'rev-parse', '--git-common-dir').stdout.strip()
        if not os.path.isabs(common):
            common = os.path.normpath(os.path.join(self.wt, common))
        exclude_path = os.path.join(common, 'info', 'exclude')
        os.makedirs(os.path.dirname(exclude_path), exist_ok=True)
        with open(exclude_path, 'w') as f:
            f.write(
                '# varic-runner: never commit runner-injected artifacts\n'
                '.varic-askpass.sh\n'
                './.env\n'
            )
        with open(exclude_path, 'a') as f:
            f.write('.env\n')

        _protect_worktree(self.wt)

        with open(exclude_path) as f:
            lines = f.read().splitlines()
        self.assertIn('.env', lines, "a legacy sweep ate the developer's line")
        # AND NOTHING ELSE IN THAT REGION EITHER. An unterminated region running to EOF is
        # ambiguous end-to-end: anything appended after our block lands inside it and is
        # indistinguishable from our own lines. So our own inert token survives too. That
        # is the deliberate trade — one dead pattern of ours (its correct twin `/.env` is
        # written beside it) against never touching a line we cannot prove is ours.
        self.assertIn(
            './.env',
            lines,
            'an AMBIGUOUS region was swept — the same guess that ate a '
            "developer's line twice already",
        )

    def test_a_LEGACY_block_is_NEVER_swept__even_when_its_extent_looks_provable(self):
        """Knowing where a region ENDS is not knowing that every line in it is ours.

        An earlier version of this rule swept any region closed by a blank line or a
        comment. A developer who appends `.env` inside an old unterminated block sits in
        that region — and the next run, appending its own header, "closes" the region
        around their line and licenses the delete. So a block written before the end marker
        existed is never swept at all. Its stale token survives (inert; the correct `/.env`
        is written beside it), which is the price of not guessing about a file we do not
        own. (PR #451 review 8)"""
        common = _git(self.wt, 'rev-parse', '--git-common-dir').stdout.strip()
        if not os.path.isabs(common):
            common = os.path.normpath(os.path.join(self.wt, common))
        exclude_path = os.path.join(common, 'info', 'exclude')
        os.makedirs(os.path.dirname(exclude_path), exist_ok=True)
        with open(exclude_path, 'w') as f:
            f.write(
                '# varic-runner: never commit runner-injected artifacts\n'
                '.varic-askpass.sh\n'
                './.env\n'
                '\n'
                '# my own ignores\n'
                '.env\n'
            )

        _protect_worktree(self.wt)

        with open(exclude_path) as f:
            lines = f.read().splitlines()
        self.assertIn('.env', lines, "the developer's own line was touched")
        self.assertIn('./.env', lines, 'an unproven legacy region was swept')
        self.assertIn('/.env', lines, 'the correct token was not written alongside')

    def test_a_bare_marker_is_NEVER_appended_over_a_region_we_did_not_write(self):
        """Review 8 asked for an end marker even when `to_add` is empty, so legacy files
        could migrate. Implementing that opens a hole: a bare marker CLOSES whatever region
        is open at EOF — on a legacy file, the old unterminated block containing whatever
        the developer appended — and the next pass reads that as proof of ownership.

        The marker is evidence that WE wrote the lines above it. This test drives the whole
        cycle on a legacy file whose patterns are all already present (so `to_add` is empty)
        and asserts the developer's line survives every pass. (PR #451 review 8)"""
        from runner.main import _EXCLUDE_END_MARKER, _RUNNER_INJECTED_PATTERNS

        common = _git(self.wt, 'rev-parse', '--git-common-dir').stdout.strip()
        if not os.path.isabs(common):
            common = os.path.normpath(os.path.join(self.wt, common))
        exclude_path = os.path.join(common, 'info', 'exclude')
        os.makedirs(os.path.dirname(exclude_path), exist_ok=True)
        with open(exclude_path, 'w') as f:
            f.write('# varic-runner: never commit runner-injected artifacts\n')
            f.write('\n'.join(_RUNNER_INJECTED_PATTERNS) + '\n')  # to_add will be empty
        with open(exclude_path, 'a') as f:
            f.write('.env\n')  # the developer's

        for _ in range(3):
            _protect_worktree(self.wt)
            with open(exclude_path) as f:
                lines = f.read().splitlines()
            self.assertIn('.env', lines, "a pass ate the developer's line")
        # and we did not stamp a boundary onto a block we never wrote
        self.assertNotIn(
            _EXCLUDE_END_MARKER, lines, 'a bare marker was appended over an unowned region'
        )

    def test_a_user_line_reading_like_our_marker_does_not_disarm_anything(self):
        """The old check was `any(marker in file)` — file-global — so a single line
        copy-pasted from a colleague's exclude file turned the protection off everywhere.
        The region parser has no file-global state: a stray marker at the top closes
        nothing that was open, and the legacy block below it stays unproven.
        (PR #451 review 8)"""
        common = _git(self.wt, 'rev-parse', '--git-common-dir').stdout.strip()
        if not os.path.isabs(common):
            common = os.path.normpath(os.path.join(self.wt, common))
        exclude_path = os.path.join(common, 'info', 'exclude')
        os.makedirs(os.path.dirname(exclude_path), exist_ok=True)
        with open(exclude_path, 'w') as f:
            f.write(
                '# varic: end\n'  # pasted in by a person
                '# varic-runner: never commit runner-injected artifacts\n'
                'node_modules\n'
                '.env\n'
            )

        _protect_worktree(self.wt)

        with open(exclude_path) as f:
            lines = f.read().splitlines()
        self.assertIn('.env', lines, 'a stray marker disarmed the protection')

    def test_a_SECOND_pass_over_a_legacy_file_still_protects_the_developer(self):
        """The file-global check made pass 2 unsafe: it found the marker on the block pass 1
        had just written and concluded the whole file was terminated, so the legacy header
        still opened a region and the developer's line was deleted on the second run. The
        region parser has no file-global state. (PR #451 review 8)"""
        common = _git(self.wt, 'rev-parse', '--git-common-dir').stdout.strip()
        if not os.path.isabs(common):
            common = os.path.normpath(os.path.join(self.wt, common))
        exclude_path = os.path.join(common, 'info', 'exclude')
        os.makedirs(os.path.dirname(exclude_path), exist_ok=True)
        with open(exclude_path, 'w') as f:
            f.write('# varic-runner: never commit runner-injected artifacts\n.varic-askpass.sh\n')
        with open(exclude_path, 'a') as f:
            f.write('.env\n')

        for _ in range(3):  # every subsequent run, not just the next one
            _protect_worktree(self.wt)
            with open(exclude_path) as f:
                lines = f.read().splitlines()
            self.assertIn('.env', lines, "a later pass ate the developer's line")

    def test_TWO_appended_lines_both_survive(self):
        """Only the LAST line used to be protected, so `.env` followed by `.DS_Store` lost
        the `.env` on the first pass. Regions are protected whole. (PR #451 review 8)"""
        _protect_worktree(self.wt)
        common = _git(self.wt, 'rev-parse', '--git-common-dir').stdout.strip()
        if not os.path.isabs(common):
            common = os.path.normpath(os.path.join(self.wt, common))
        exclude_path = os.path.join(common, 'info', 'exclude')
        with open(exclude_path, 'a') as f:
            f.write('.env\n.DS_Store\n')

        _protect_worktree(self.wt)

        with open(exclude_path) as f:
            lines = f.read().splitlines()
        self.assertIn('.env', lines)
        self.assertIn('.DS_Store', lines)

    def test_our_block_is_CLOSED_so_the_next_pass_knows_where_we_stop(self):
        _protect_worktree(self.wt)
        common = _git(self.wt, 'rev-parse', '--git-common-dir').stdout.strip()
        if not os.path.isabs(common):
            common = os.path.normpath(os.path.join(self.wt, common))
        with open(os.path.join(common, 'info', 'exclude')) as f:
            lines = f.read().splitlines()
        from runner.main import _EXCLUDE_END_MARKER

        self.assertIn(
            _EXCLUDE_END_MARKER,
            lines,
            'our block has no terminator, so the next sweep owns the rest of the file',
        )
        # and it must come AFTER our patterns, not before them
        self.assertGreater(lines.index(_EXCLUDE_END_MARKER), lines.index('/.env'))

    def test_the_runner_NEVER_REWRITES_the_exclude_file__only_appends(self):
        """THE RULE, after nine review rounds spent inside the alternative.

        `.git/info/exclude` is the developer's private per-clone ignore file. This code
        briefly also REMOVED superseded patterns from it, and three successive attempts to
        decide which lines were ours each shipped with a hole: delete-anywhere (would have
        eaten real lines out of this very repo's exclude file, where `.env` sits under a
        `# claude-code-runtime` header), then a last-line heuristic, then ownership-by-
        closure. Two thirds of the findings in review rounds 6-9 were in that removal path;
        none were ever in the append path.

        So: append only. Every byte that was in the file before a run is still there,
        byte-for-byte, after it — including line endings we did not write.
        (PR #451 review 9)"""
        common = _git(self.wt, 'rev-parse', '--git-common-dir').stdout.strip()
        if not os.path.isabs(common):
            common = os.path.normpath(os.path.join(self.wt, common))
        exclude_path = os.path.join(common, 'info', 'exclude')
        os.makedirs(os.path.dirname(exclude_path), exist_ok=True)
        before = (
            '# claude-code-runtime\r\n'  # a foreign tool's block, CRLF
            '.env\r\n'  # <- the shape we used to delete
            './.env\r\n'
            '# varic-runner: never commit runner-injected artifacts\r\n'
            '.varic-askpass.sh\r\n'
        )
        with open(exclude_path, 'w', newline='') as f:
            f.write(before)

        for _ in range(3):
            _protect_worktree(self.wt)

        with open(exclude_path, newline='') as f:
            raw = f.read()
        self.assertTrue(
            raw.startswith(before),
            f'the runner modified bytes it did not write:\n{raw[: len(before) + 40]!r}',
        )
        # and the protection it DOES provide is still in place
        self._write('.env', 'OURS=1')
        self.assertEqual(_git(self.wt, 'check-ignore', '.env').returncode, 0)

    def test_idempotent_no_duplicate_lines(self):
        _protect_worktree(self.wt)
        _protect_worktree(self.wt)
        common = _git(self.wt, 'rev-parse', '--git-common-dir').stdout.strip()
        if not os.path.isabs(common):
            common = os.path.normpath(os.path.join(self.wt, common))
        with open(os.path.join(common, 'info', 'exclude')) as f:
            # LINE count, not substring count — 'node_modules' (the no-slash symlink
            # guard) is a substring of 'node_modules/'; patterns are line-based.
            lines = f.read().splitlines()
        for p in _RUNNER_INJECTED_PATTERNS:
            self.assertEqual(lines.count(p), 1, f'{p} duplicated in exclude')

    def test_node_modules_symlink_is_ignored(self):
        """BLOCKER regression (fast-lane review): a trailing-slash git pattern matches
        DIRECTORIES only — a node_modules SYMLINK planted in the worktree used to be
        staged by git add -A and ship in the customer PR. The bare no-slash twin
        pattern must cover it."""
        _protect_worktree(self.wt)
        target = os.path.join(self.tmp, 'shared-node-modules')
        os.makedirs(os.path.join(target, 'pkg'), exist_ok=True)
        os.symlink(target, os.path.join(self.wt, 'node_modules'))

        r = _git(self.wt, 'check-ignore', 'node_modules')
        self.assertEqual(r.returncode, 0, 'node_modules SYMLINK not ignored')
        _git(self.wt, 'add', '-A')
        staged = _git(self.wt, 'diff', '--cached', '--name-only').stdout
        self.assertNotIn('node_modules', staged)

    def test_exclude_lands_in_shared_common_dir(self):
        # A sub-worktree shares the same common .git, so the single write protects it too.
        _protect_worktree(self.wt)
        sub = os.path.join(self.tmp, 'sub')
        _git(self.wt, 'worktree', 'add', '-q', sub, 'HEAD')
        with open(os.path.join(sub, 'CODEBASE_RULEBOOK.md'), 'w') as f:
            f.write('x')
        r = _git(sub, 'check-ignore', 'CODEBASE_RULEBOOK.md')
        self.assertEqual(r.returncode, 0, 'sub-worktree not protected by the single write')


if __name__ == '__main__':
    unittest.main()
