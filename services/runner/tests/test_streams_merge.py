"""Streams Sprint-2 merge mechanics — deterministic tests (no network/Claude).

These exercise the SHIPPED git logic (_git_sync_branch / _git_ship_branch) with injected
fake resolvers, plus the resolver-output parser. The real-`claude -p` path (additive ->
auto-resolve, contradictory -> ask) is validated separately in docs/spikes/ (Phase 0 +
the merge spike) — kept out of the unit suite so it stays fast and offline.

Also covers the post-rebase build gate (_build_test_gate): the packaged-desktop
"npm is not on the stripped GUI PATH" regression (missing tool must SKIP the gate,
never raise / never wedge a sync) alongside the genuine-build-failure path.
"""

import json
import os
import shutil
import stat
import subprocess
import tempfile
import unittest
from unittest import mock

from runner.main import (
    _build_test_gate,
    _git_ship_branch,
    _git_sync_branch,
    _lockfile_sig,
    _parse_claude_resolution,
    _provision_worktree_deps,
)


def _git(d, *a):
    return subprocess.run(['git', '-C', d, *a], capture_output=True, text=True)


def _write(d, rel, content):
    with open(os.path.join(d, rel), 'w') as f:
        f.write(content)


def _read(d, rel):
    with open(os.path.join(d, rel)) as f:
        return f.read()


class _RepoMixin(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='streams-merge-')
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))

    def _repo(self, name):
        d = os.path.join(self.tmp, name)
        os.makedirs(d)
        _git(d, 'init', '-q', '-b', 'main')
        _git(d, 'config', 'user.email', 's@l')
        _git(d, 'config', 'user.name', 's')
        return d

    def _commit(self, d, msg):
        _git(d, 'add', '-A')
        _git(d, 'commit', '-qm', msg)

    def _conflict_repo(self, name):
        """main and a 'stream' branch both edit the same header line. Leaves the primary
        worktree on main so 'stream' is free for a worktree (mirrors prod: user on main)."""
        d = self._repo(name)
        _write(d, 'header.html', '<header class="site">x</header>\n')
        self._commit(d, 'v0')
        _git(d, 'branch', 'stream')
        _write(d, 'header.html', '<header class="site" data-cart>x</header>\n')
        self._commit(d, 'main: cart')
        _git(d, 'checkout', '-q', 'stream')
        _write(d, 'header.html', '<header class="site theme-navy">x</header>\n')
        self._commit(d, 'stream: navy')
        _git(d, 'checkout', '-q', 'main')
        return d


class TestSync(_RepoMixin):
    COMBINED = '<header class="site theme-navy" data-cart>x</header>\n'

    def test_clean_rebase_no_resolver(self):
        d = self._repo('clean')
        _write(d, 'a.txt', 'A0\n')
        _write(d, 'b.txt', 'B0\n')
        self._commit(d, 'v0')
        _git(d, 'branch', 'stream')
        _write(d, 'b.txt', 'B-main\n')
        self._commit(d, 'main edits b')
        _git(d, 'checkout', '-q', 'stream')
        _write(d, 'a.txt', 'A-stream\n')
        self._commit(d, 'stream edits a')
        _git(d, 'checkout', '-q', 'main')
        wt = os.path.join(self.tmp, 'clean-wt')
        _git(d, 'worktree', 'add', '-q', wt, 'stream')
        called = []
        res = _git_sync_branch(wt, 'refs/heads/main', lambda *x: called.append(1) or {})
        self.assertEqual(res['outcome'], 'synced')
        self.assertFalse(called, 'resolver must not be called for a non-overlapping rebase')
        self.assertEqual(_read(wt, 'b.txt'), 'B-main\n')

    def test_conflict_autoresolved(self):
        d = self._conflict_repo('auto')
        wt = os.path.join(self.tmp, 'auto-wt')
        _git(d, 'worktree', 'add', '-q', wt, 'stream')
        res = _git_sync_branch(
            wt,
            'refs/heads/main',
            lambda f, b, t, c: {'content': self.COMBINED, 'confidence': 'clean'},
        )
        self.assertEqual(res['outcome'], 'synced')
        h = _read(wt, 'header.html')
        self.assertIn('theme-navy', h)
        self.assertIn('data-cart', h)
        self.assertNotIn('<<<<<<', h)

    def test_conflict_ask_surfaces_plainlanguage(self):
        d = self._conflict_repo('ask')
        wt = os.path.join(self.tmp, 'ask-wt')
        _git(d, 'worktree', 'add', '-q', wt, 'stream')
        res = _git_sync_branch(
            wt,
            'refs/heads/main',
            lambda f, b, t, c: {
                'content': None,
                'confidence': 'ask',
                'detail': 'Both changed the header background; pick one.',
                'options': ['Keep navy', 'Keep green'],
            },
        )
        self.assertEqual(res['outcome'], 'conflict')
        self.assertIn('header', res['conflict_detail'])
        self.assertEqual(res['conflict_options'], ['Keep navy', 'Keep green'])
        # rebase must be aborted cleanly (no markers / no in-progress rebase left behind)
        self.assertFalse(os.path.exists(os.path.join(wt, '.git', 'rebase-merge')))


class TestShip(_RepoMixin):
    COMBINED = '<header class="site theme-navy" data-cart>x</header>\n'

    def _synced_repo(self, name):
        """Build a repo whose 'stream' branch has been synced (rebased) on top of main, then
        leave the primary worktree on main (clean). main is now a fast-forward ancestor of stream."""
        d = self._conflict_repo(name)
        wt = os.path.join(self.tmp, name + '-wt')
        _git(d, 'worktree', 'add', '-q', wt, 'stream')
        _git_sync_branch(
            wt,
            'refs/heads/main',
            lambda f, b, t, c: {'content': self.COMBINED, 'confidence': 'clean'},
        )
        _git(d, 'worktree', 'remove', '--force', wt)
        return d

    def test_local_ff_only_ships_on_checked_out_default(self):
        # LOCAL shape: the user's clone is checked out on main (current HEAD) with a clean tree.
        d = self._synced_repo('localship')
        with mock.patch('runner.main.LOCAL_REPO', d):
            res = _git_ship_branch(d, 'stream', 'main')
        self.assertEqual(res['outcome'], 'shipped')
        self.assertEqual(_git(d, 'rev-parse', 'main').stdout, _git(d, 'rev-parse', 'stream').stdout)
        # ff-only ship moved HEAD AND updated the working tree (not just the ref).
        self.assertIn('theme-navy', _read(d, 'header.html'))
        self.assertIn('data-cart', _read(d, 'header.html'))

    def test_local_dirty_tree_refused_with_note(self):
        # Dirty working tree must REFUSE with a plain note (never a silent fail, never partial ship).
        d = self._synced_repo('dirtyship')
        _write(d, 'header.html', 'uncommitted local edit\n')
        with mock.patch('runner.main.LOCAL_REPO', d):
            res = _git_ship_branch(d, 'stream', 'main')
        self.assertEqual(res['outcome'], 'failed')
        self.assertTrue(res.get('note'), 'a dirty-tree refusal must carry a note')
        self.assertTrue('stash' in res['note'].lower() or 'commit' in res['note'].lower())
        self.assertNotEqual(
            _git(d, 'rev-parse', 'main').stdout, _git(d, 'rev-parse', 'stream').stdout
        )

    def test_cloud_push_ships_to_origin_when_default_not_checked_out(self):
        # CLOUD shape: default NOT the current HEAD -> ship FF-PUSHES the stream tip to origin/main.
        # (No more local-only `branch -f`: cloud must actually move origin or it isn't shipped.)
        d = self._synced_repo('cloudship')
        origin = os.path.join(os.path.dirname(d), 'cloudship-origin.git')
        subprocess.run(['git', 'init', '-q', '--bare', '-b', 'main', origin], check=True)
        _git(d, 'remote', 'add', 'origin', origin)
        _git(d, 'push', '-q', 'origin', 'main')
        _git(d, 'checkout', '-q', '--detach')
        fake_url = f'https://github.com/{origin}.git'
        _git(d, 'config', f'url.{origin}.insteadOf', fake_url)
        with mock.patch('runner.main._repo_path', lambda repo: origin):
            res = _git_ship_branch(
                d, 'stream', 'main', creds={'github_token': 'x', 'github_repo': origin}
            )
        self.assertEqual(res['outcome'], 'shipped', res)
        self.assertEqual(
            _git(origin, 'rev-parse', 'main').stdout, _git(d, 'rev-parse', 'stream').stdout
        )
        self.assertEqual(res['last_main_sha'], _git(d, 'rev-parse', 'stream').stdout.strip())

    def test_ship_refused_when_behind(self):
        d = self._conflict_repo('behind')  # not synced -> stream behind main
        _git(d, 'checkout', '-q', '--detach')
        with mock.patch('runner.main.LOCAL_REPO', d):  # LOCAL behind-guard (cloud ff-checks origin)
            res = _git_ship_branch(d, 'stream', 'main')
        self.assertEqual(res['outcome'], 'failed')
        self.assertIn('behind', res['note'])

    def test_ship_missing_stream_branch_reports_real_reason(self):
        # F17: the stream branch was never created (the F16 class) -> ship must surface the REAL
        # reason ("produced no work / missing"), NEVER "behind main — sync before ship" (sync can
        # not conjure a branch that doesn't exist; that misreport is what masked F16).
        d = self._repo('missingship')
        _write(d, 'a.txt', 'A0\n')
        self._commit(d, 'v0')
        res = _git_ship_branch(d, 'runner/stream-7', 'main')
        self.assertEqual(res['outcome'], 'failed')
        self.assertNotIn('behind', res['note'].lower())
        self.assertTrue(
            any(w in res['note'].lower() for w in ('missing', 'no work', 'no commits')), res['note']
        )

    def test_ship_unrelated_branch_reports_real_reason(self):
        # A branch with an unrelated root (shares no history with main) -> real reason, not "behind".
        d = self._repo('unrelatedship')
        _write(d, 'a.txt', 'A0\n')
        self._commit(d, 'v0')
        _git(d, 'checkout', '-q', '--orphan', 'stream')
        _git(d, 'rm', '-rfq', '.')
        _write(d, 'b.txt', 'B\n')
        self._commit(d, 'orphan root')
        _git(d, 'checkout', '-q', 'main')
        with mock.patch('runner.main.LOCAL_REPO', d):  # LOCAL unrelated-history guard
            res = _git_ship_branch(d, 'stream', 'main')
        self.assertEqual(res['outcome'], 'failed')
        self.assertNotIn('behind', res['note'].lower())
        self.assertIn('unrelated', res['note'].lower())

    def test_local_ship_refused_when_default_checked_out_elsewhere(self):
        # LOCAL shape with the default checked out in ANOTHER worktree -> refuse (don't disturb it).
        # (This is a LOCAL-only guard now: cloud ships by PUSHING to origin, which needs no local
        # checkout, so a checked-out branch in the throwaway clone is irrelevant there.)
        d = self._synced_repo('inuse')
        _git(d, 'checkout', '-q', '--detach')  # primary HEAD off main
        other = os.path.join(self.tmp, 'inuse-main-wt')
        _git(d, 'worktree', 'add', '-q', other, 'main')
        with mock.patch('runner.main.LOCAL_REPO', d):
            res = _git_ship_branch(d, 'stream', 'main')
        self.assertEqual(res['outcome'], 'failed')
        self.assertIn('checked out', res['note'])


class TestParseResolution(unittest.TestCase):
    def test_clean(self):
        text = (
            '===RESOLVED===\n<a/>\n===EXPLAIN===\ncombined both.\n'
            '===OPTIONS===\n\n===CONFIDENCE===\nclean — additive'
        )
        r = _parse_claude_resolution(text)
        self.assertEqual(r['confidence'], 'clean')
        self.assertEqual(r['content'], '<a/>')
        self.assertIn('combined', r['detail'])

    def test_ask(self):
        text = (
            '===RESOLVED===\n(needs your choice)\n===EXPLAIN===\nthey contradict.\n'
            '===OPTIONS===\n- Keep navy\n- Keep green\n===CONFIDENCE===\nask — business call'
        )
        r = _parse_claude_resolution(text)
        self.assertEqual(r['confidence'], 'ask')
        self.assertIsNone(r['content'])
        self.assertEqual(r['options'], ['Keep navy', 'Keep green'])


class TestBuildTestGate(unittest.TestCase):
    """The post-rebase build gate. Regression: a packaged desktop runner inherits the
    stripped macOS GUI PATH (/usr/bin:/bin:/usr/sbin:/sbin) with no user node/npm, so
    `npm run build` raised FileNotFoundError that surfaced as a bogus 'ship didn't
    finish' merge note. The gate must SKIP (return ok=True) when the tool is missing,
    while STILL failing on a genuine non-zero build."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='build-gate-')
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))

    def _wt(self, name, scripts):
        """A worktree dir with a package.json carrying the given scripts map. A node_modules dir
        is pre-created so `_provision_worktree_deps` short-circuits to 'ready' — these tests
        exercise the BUILD step, not dependency provisioning (that has its own class below)."""
        d = os.path.join(self.tmp, name)
        os.makedirs(d)
        os.makedirs(os.path.join(d, 'node_modules'))
        with open(os.path.join(d, 'package.json'), 'w') as f:
            json.dump({'name': name, 'scripts': scripts}, f)
        return d

    def _npmless_path(self):
        """A PATH pointing only at an empty dir — guarantees `npm` cannot resolve, so
        subprocess.run(['npm', ...]) raises FileNotFoundError exactly like the packaged
        desktop app on the stripped GUI PATH. This is the REAL reproduction, not a mock."""
        empty = os.path.join(self.tmp, 'empty-path-dir')
        os.makedirs(empty, exist_ok=True)
        return empty

    def _fake_npm(self, name, exit_code):
        """Drop an executable shim named `npm` into a fresh dir and return that dir, so a
        genuine `npm run build` runs a real subprocess that exits with `exit_code`."""
        bindir = os.path.join(self.tmp, name + '-bin')
        os.makedirs(bindir, exist_ok=True)
        shim = os.path.join(bindir, 'npm')
        with open(shim, 'w') as f:
            f.write(
                '#!/bin/sh\n'
                'echo "npm build output line" >&1\n'
                'echo "a build error occurred" >&2\n'
                f'exit {exit_code}\n'
            )
        os.chmod(shim, os.stat(shim).st_mode | stat.S_IEXEC | stat.S_IXGRP | stat.S_IXOTH)
        return bindir

    # ── missing-tool regression (fails against pre-fix code, passes now) ──────
    def test_missing_npm_skips_gate_clean(self):
        """PATH stripped to an npm-less dir => the gate must return (True, <skip note>),
        NOT raise. Against the pre-fix code (which only caught TimeoutExpired) this call
        raised FileNotFoundError out of the function, so this test ERRORED — proving the
        regression is really caught. Verified empirically before writing this test."""
        wt = self._wt('needs-build', {'build': 'tsc -p .'})
        with mock.patch.dict(os.environ, {'PATH': self._npmless_path()}, clear=False):
            ok, note = _build_test_gate(wt)
        self.assertTrue(ok, 'a missing build tool must SKIP the gate, never fail/raise')
        self.assertIn('npm', note.lower())
        # the note must explain WHY it skipped, not leak a raw traceback/Errno
        self.assertNotIn('traceback', note.lower())
        self.assertNotIn('errno', note.lower())

    def test_broken_npm_oserror_propagates(self):
        """Only 'not found' skips. A present-but-BROKEN npm (PermissionError / ENOEXEC on a
        mis-shimmed binary) is a real environment fault — the gate must NOT swallow it as a
        passed/skipped gate. It propagates to the caller's failed-op handler instead, so the
        user sees a genuine failure rather than an unverified ship masquerading as verified."""
        wt = self._wt('needs-build-2', {'build': 'vite build'})
        with mock.patch(
            'runner.main.subprocess.run', side_effect=PermissionError(13, 'Permission denied')
        ):
            with self.assertRaises(OSError):
                _build_test_gate(wt)

    # ── genuine build failure still fails (guards against a too-broad catch) ──
    def test_real_build_failure_still_fails(self):
        """A REAL npm on PATH whose build exits non-zero must return ok=False. This is the
        counterweight: the missing-tool SKIP must not accidentally swallow true failures."""
        wt = self._wt('bad-build', {'build': 'exit 1'})
        bindir = self._fake_npm('bad', exit_code=1)
        newpath = bindir + os.pathsep + os.environ.get('PATH', '')
        with mock.patch.dict(os.environ, {'PATH': newpath}, clear=False):
            ok, note = _build_test_gate(wt)
        self.assertFalse(ok, 'a non-zero npm build must FAIL the gate')
        # the failing build's output is surfaced in the note (tail of stderr/stdout)
        self.assertTrue(note, 'a build failure must carry the build output as its note')

    def test_real_build_success_passes(self):
        """Symmetric happy path: a real npm on PATH exiting 0 => ok=True."""
        wt = self._wt('good-build', {'build': 'echo ok'})
        bindir = self._fake_npm('good', exit_code=0)
        newpath = bindir + os.pathsep + os.environ.get('PATH', '')
        with mock.patch.dict(os.environ, {'PATH': newpath}, clear=False):
            ok, _note = _build_test_gate(wt)
        self.assertTrue(ok, 'a zero-exit npm build must PASS the gate')

    # ── short-circuits: never even reach npm ──────────────────────────────────
    def test_no_package_json_passes_without_npm(self):
        """No package.json => nothing to build => pass, even with npm absent (must not
        vacuously mask the missing-tool test: that one carries a build script)."""
        d = os.path.join(self.tmp, 'nopkg')
        os.makedirs(d)
        with mock.patch.dict(os.environ, {'PATH': self._npmless_path()}, clear=False):
            ok, note = _build_test_gate(d)
        self.assertTrue(ok)
        self.assertIn('no build', note.lower())

    def test_no_build_script_passes_without_npm(self):
        """package.json present but no `build` script => pass; npm is never invoked."""
        wt = self._wt('scriptless', {'test': 'jest'})
        with mock.patch(
            'runner.main.subprocess.run',
            side_effect=AssertionError('npm must not be invoked when no build script'),
        ):
            ok, note = _build_test_gate(wt)
        self.assertTrue(ok)
        self.assertIn('no build script', note.lower())


class TestProvisionWorktreeDeps(unittest.TestCase):
    """`_provision_worktree_deps` — the fix for `sh: vite: command not found`. A fresh sync/ship
    worktree has NO node_modules, so `npm run build` couldn't find the project-local build tool
    (vite/tsc). The helper borrows the shared install when deps are unchanged, does an isolated
    install when a stream added a package (so a stale borrow can't false-fail), and SKIPs when
    neither is possible — never wedging a sync/ship on a missing environment."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='provision-')
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))

    def _proj(self, name, lock=None, with_nm=False):
        d = os.path.join(self.tmp, name)
        os.makedirs(d)
        with open(os.path.join(d, 'package.json'), 'w') as f:
            json.dump({'name': name, 'scripts': {'build': 'vite build'}}, f)
        if lock is not None:
            with open(os.path.join(d, 'package-lock.json'), 'w') as f:
                f.write(lock)
        if with_nm:
            os.makedirs(os.path.join(d, 'node_modules'))
        return d

    def test_existing_node_modules_is_ready_without_install(self):
        """A worktree that already has node_modules is 'ready' — never installs, never touches
        the shared dir (guards against needless slow re-installs)."""
        proj = self._proj('has-nm', lock='LOCK', with_nm=True)
        shared = self._proj('shared', lock='LOCK', with_nm=True)
        with mock.patch(
            'runner.main._npm_install',
            side_effect=AssertionError('must not install when node_modules exists'),
        ):
            self.assertEqual(_provision_worktree_deps(proj, shared), 'ready')

    def test_deps_match_symlinks_shared(self):
        """Unchanged deps (identical lockfile) => symlink the shared node_modules (instant, the
        common case). No install."""
        proj = self._proj('match-wt', lock='SAME')  # no node_modules
        shared = self._proj('match-shared', lock='SAME', with_nm=True)
        with mock.patch(
            'runner.main._npm_install',
            side_effect=AssertionError('must not install when deps match'),
        ):
            self.assertEqual(_provision_worktree_deps(proj, shared), 'ready')
        link = os.path.join(proj, 'node_modules')
        self.assertTrue(os.path.islink(link), 'a matching-deps borrow must be a symlink')
        self.assertEqual(
            os.path.realpath(link), os.path.realpath(os.path.join(shared, 'node_modules'))
        )

    def test_deps_differ_triggers_isolated_install(self):
        """A stream added/updated a package (lockfiles differ) => the shared borrow would be
        stale, so install into the worktree's OWN dir. The shared node_modules is NOT symlinked."""
        proj = self._proj('diff-wt', lock='NEW-PACKAGE-ADDED')
        shared = self._proj('diff-shared', lock='OLD', with_nm=True)

        def fake_install(p):
            os.makedirs(os.path.join(p, 'node_modules'), exist_ok=True)  # a real, isolated install
            return True

        with mock.patch('runner.main._npm_install', side_effect=fake_install) as m:
            self.assertEqual(_provision_worktree_deps(proj, shared), 'ready')
        m.assert_called_once_with(proj)
        nm = os.path.join(proj, 'node_modules')
        self.assertTrue(os.path.isdir(nm))
        self.assertFalse(
            os.path.islink(nm), 'a changed-deps install must be a REAL dir, not a stale borrow'
        )

    def test_no_shared_and_no_install_skips(self):
        """Nothing to borrow (no shared dir) and install unavailable (offline/no npm) => 'skip',
        so the caller passes the gate rather than false-failing on a missing environment."""
        proj = self._proj('lonely', lock='X')
        with mock.patch('runner.main._npm_install', return_value=False):
            self.assertEqual(_provision_worktree_deps(proj, ''), 'skip')
        self.assertFalse(os.path.exists(os.path.join(proj, 'node_modules')))

    def test_deps_differ_install_fails_skips_not_stale_borrow(self):
        """Changed deps + failed install must SKIP — NOT fall back to symlinking the stale shared
        install (which would surface a misleading `cannot resolve <new package>` build failure)."""
        proj = self._proj('diff-fail-wt', lock='NEW')
        shared = self._proj('diff-fail-shared', lock='OLD', with_nm=True)
        with mock.patch('runner.main._npm_install', return_value=False):
            self.assertEqual(_provision_worktree_deps(proj, shared), 'skip')
        self.assertFalse(
            os.path.exists(os.path.join(proj, 'node_modules')),
            'must not borrow a stale node_modules when deps changed',
        )

    def test_lockfile_sig_distinguishes_dep_sets(self):
        """Signature is stable for identical lockfiles and differs for different ones — the basis
        of the borrow-vs-install decision."""
        a = self._proj('sig-a', lock='CONTENT-1')
        b = self._proj('sig-b', lock='CONTENT-1')
        c = self._proj('sig-c', lock='CONTENT-2')
        self.assertEqual(_lockfile_sig(a), _lockfile_sig(b))
        self.assertNotEqual(_lockfile_sig(a), _lockfile_sig(c))


if __name__ == '__main__':
    unittest.main()
