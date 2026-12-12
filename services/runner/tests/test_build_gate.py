"""The deterministic build gate — the one thing in the pipeline that RUNS the code.

It is borrow-only (never an install at gate time), gate-scoped (the borrowed symlink is
removed after), honest-skips with distinct reasons, and never raises.

Was `test_fast_lane.py`: the gate was written for the preview fast lane, and these tests
came with it. The lane is gone; the gate is not — `_build_gate_baselined` calls it for
every ordinary ticket, which is why this file outlived the feature that motivated it.
"""

import json
import os
import shutil
import tempfile
import unittest
from contextlib import ExitStack
from unittest.mock import MagicMock, patch

from runner import main


def _write_pkg(d, scripts):
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, 'package.json'), 'w') as f:
        json.dump({'scripts': scripts}, f)


class BuildGateTests(unittest.TestCase):
    """Gate is BORROW-ONLY (no install at gate time), gate-scoped (symlink removed after),
    honest-skips with distinct reasons, and never raises."""

    def _shared_clone(self, stack, sub=''):
        """A warm shared clone whose package.json sig matches _write_pkg's; REPO_ROOT patched."""
        shared = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, shared, True)
        d = os.path.join(shared, sub) if sub else shared
        _write_pkg(d, {'build': 'x'})
        os.makedirs(os.path.join(d, 'node_modules', 'pkg'))
        stack.enter_context(patch.object(main, 'REPO_ROOT', shared))
        return shared

    def test_passes_and_removes_borrowed_symlink(self):
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            _write_pkg(tmp, {'build': 'x'})
            self._shared_clone(stack)
            nm = os.path.join(tmp, 'node_modules')
            seen = {}

            def fake_run(*a, **k):
                seen['link_during_build'] = os.path.islink(nm)
                return MagicMock(returncode=0, stdout='', stderr='')

            stack.enter_context(patch.object(main.shutil, 'which', return_value='/usr/bin/npm'))
            run = stack.enter_context(patch.object(main.subprocess, 'run', side_effect=fake_run))
            self.assertEqual(main._build_gate(tmp), ([], 'passed'))
            self.assertEqual(run.call_args[0][0], ['npm', 'run', 'build'])
            self.assertEqual(run.call_args[1]['cwd'], tmp)
            self.assertTrue(seen['link_during_build'])
            self.assertFalse(os.path.lexists(nm))  # removed — never left for an agent step

    def test_failed_build_feeds_fails_and_still_removes_symlink(self):
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            _write_pkg(tmp, {'build': 'x'})
            self._shared_clone(stack)
            stack.enter_context(patch.object(main.shutil, 'which', return_value='/usr/bin/npm'))
            stack.enter_context(
                patch.object(
                    main.subprocess,
                    'run',
                    return_value=MagicMock(returncode=1, stdout='boom', stderr=''),
                )
            )
            fails, note = main._build_gate(tmp)
            self.assertEqual(fails, ['build gate failed: boom'])
            self.assertEqual(note, 'failed')
            self.assertFalse(os.path.lexists(os.path.join(tmp, 'node_modules')))

    def test_borrow_only_never_installs(self):
        # Nothing borrowable (cold clone) → honest skip; _npm_install NEVER runs at gate time.
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as cold:
            _write_pkg(tmp, {'build': 'x'})
            with (
                patch.object(main, 'REPO_ROOT', cold),
                patch.object(main.shutil, 'which', return_value='/usr/bin/npm'),
                patch.object(main, '_npm_install') as install,
                patch.object(main.subprocess, 'run') as run,
            ):
                self.assertEqual(
                    main._build_gate(tmp),
                    ([], 'skipped(deps unavailable (clone not warmed))'),
                )
            install.assert_not_called()
            run.assert_not_called()

    def test_no_package_json_skips(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(
                main._build_gate(tmp), ([], 'skipped(no package.json or python project)')
            )

    def test_no_build_script_skips(self):
        with tempfile.TemporaryDirectory() as tmp:
            _write_pkg(tmp, {})
            self.assertEqual(main._build_gate(tmp), ([], 'skipped(no build script)'))

    def test_missing_npm_honest_skip(self):
        with tempfile.TemporaryDirectory() as tmp:
            _write_pkg(tmp, {'build': 'x'})
            with patch.object(main.shutil, 'which', return_value=None):
                self.assertEqual(main._build_gate(tmp), ([], 'skipped(npm unavailable)'))

    def test_timeout_is_honest_skip_and_removes_symlink(self):
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            _write_pkg(tmp, {'build': 'x'})
            self._shared_clone(stack)
            stack.enter_context(patch.object(main.shutil, 'which', return_value='/usr/bin/npm'))
            stack.enter_context(
                patch.object(
                    main.subprocess,
                    'run',
                    side_effect=main.subprocess.TimeoutExpired(cmd='npm', timeout=420),
                )
            )
            self.assertEqual(main._build_gate(tmp), ([], 'skipped(build timed out)'))
            self.assertFalse(os.path.lexists(os.path.join(tmp, 'node_modules')))

    def _oom_build(self, rc, out=''):
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            _write_pkg(tmp, {'build': 'x'})
            self._shared_clone(stack)
            stack.enter_context(patch.object(main.shutil, 'which', return_value='/usr/bin/npm'))
            stack.enter_context(
                patch.object(
                    main.subprocess,
                    'run',
                    return_value=MagicMock(returncode=rc, stdout='', stderr=out),
                )
            )
            got = main._build_gate(tmp)
            self.assertFalse(os.path.lexists(os.path.join(tmp, 'node_modules')))
            return got

    def test_a_build_killed_for_memory_is_an_honest_skip_never_a_fail(self):
        """2026-12-11: node OOM-killed in the box's slice after the agent committed. A fail
        here runs fix attempts and then deletes the ticket's branch: the work is lost."""
        oom = ([], 'skipped(build ran out of memory)')
        # Measured: npm exits 137 and prints "Killed" when its node is OOM-killed.
        self.assertEqual(self._oom_build(137, 'Killed'), oom)
        self.assertEqual(self._oom_build(-9), oom)

    def test_a_build_that_merely_says_killed_or_hits_the_heap_limit_still_fails(self):
        # V8's own heap limit is something a regression can cause: a normal, baselined fail.
        for rc, out in (
            (1, 'sh: line 1:  4242 Killed   vite build'),
            (1, 'npm error signal SIGKILL'),
            (134, 'FATAL ERROR: Reached heap limit - JavaScript heap out of memory'),
        ):
            fails, note = self._oom_build(rc, out)
            self.assertEqual(note, 'failed', out)
            self.assertTrue(fails, out)

    def test_the_verify_build_does_not_fail_a_ticket_for_memory(self):
        with tempfile.TemporaryDirectory() as tmp:
            _write_pkg(os.path.join(tmp, 'frontend'), {'build': 'x'})
            with (
                patch.object(main, '_provision_worktree_deps', return_value='ok'),
                patch.object(
                    main.subprocess,
                    'run',
                    return_value=MagicMock(returncode=137, stdout='', stderr='ERROR: x\nKilled'),
                ),
            ):
                self.assertEqual(main._run_frontend_build(tmp), '')
                self.assertEqual(main._verify_ticket('frontend', ['frontend/src/a.ts'], tmp), [])

    def test_frontend_dir_selected_over_root(self):
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            fe = os.path.join(tmp, 'frontend')
            _write_pkg(fe, {'build': 'x'})
            self._shared_clone(stack, sub='frontend')
            stack.enter_context(patch.object(main.shutil, 'which', return_value='/usr/bin/npm'))
            run = stack.enter_context(
                patch.object(
                    main.subprocess,
                    'run',
                    return_value=MagicMock(returncode=0, stdout='', stderr=''),
                )
            )
            self.assertEqual(main._build_gate(tmp), ([], 'passed'))
            self.assertEqual(run.call_args[1]['cwd'], fe)
            self.assertFalse(os.path.lexists(os.path.join(fe, 'node_modules')))

    def test_preexisting_real_node_modules_kept(self):
        with tempfile.TemporaryDirectory() as tmp:
            _write_pkg(tmp, {'build': 'x'})
            nm = os.path.join(tmp, 'node_modules')
            os.makedirs(os.path.join(nm, 'pkg'))
            with (
                patch.object(main.shutil, 'which', return_value='/usr/bin/npm'),
                patch.object(
                    main.subprocess,
                    'run',
                    return_value=MagicMock(returncode=0, stdout='', stderr=''),
                ),
            ):
                self.assertEqual(main._build_gate(tmp), ([], 'passed'))
            self.assertTrue(os.path.isdir(nm))  # the worktree's own dir is never deleted

    def test_unexpected_exception_skips_never_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            _write_pkg(tmp, {'build': 'x'})
            with patch.object(main.shutil, 'which', side_effect=RuntimeError('boom')):
                fails, note = main._build_gate(tmp)
            self.assertEqual(fails, [])
            self.assertTrue(note.startswith('skipped(gate error:'))


class CloneDepsTests(unittest.TestCase):
    """_ensure_clone_deps: kill-switch, marker-after-success, sig recomputed under lock."""

    def setUp(self):
        self.repos = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.repos, True)
        self.clone = os.path.join(self.repos, 'proj')
        _write_pkg(self.clone, {'build': 'x'})
        with open(os.path.join(self.clone, 'package-lock.json'), 'w') as f:
            f.write('{"lockfileVersion": 3}')
        self.meta = os.path.join(self.repos, '.deps-meta', 'proj')

    def _patched(self, **over):
        base = dict(
            REPOS_DIR=self.repos,
            REPO_ROOT=self.clone,
            LOCAL_REPO='',
            PER_PROJECT_REPO='1',
            WARM_DEPS='1',
        )
        base.update(over)
        stack = ExitStack()
        for k, v in base.items():
            stack.enter_context(patch.object(main, k, v))
        return stack

    def test_warm_deps_kill_switch(self):
        with self._patched(WARM_DEPS='0'), patch.object(main, '_npm_install') as install:
            main._ensure_clone_deps()
        install.assert_not_called()
        self.assertFalse(os.path.isdir(self.meta))

    def test_local_repo_inert(self):
        with (
            self._patched(LOCAL_REPO='/some/checkout'),
            patch.object(main, '_npm_install') as install,
        ):
            main._ensure_clone_deps()
        install.assert_not_called()

    def test_marker_written_only_after_successful_install(self):
        with self._patched(), patch.object(main, '_npm_install', return_value=False):
            main._ensure_clone_deps()
        self.assertFalse(os.path.exists(os.path.join(self.meta, 'root.sig')))
        with self._patched(), patch.object(main, '_npm_install', return_value=True):
            main._ensure_clone_deps()
        with open(os.path.join(self.meta, 'root.sig')) as f:
            self.assertEqual(f.read(), main._lockfile_sig(self.clone))

    def test_sig_recomputed_under_lock(self):
        # pre-lock sees 's1'; under the flock the sig is recomputed ('s2') and the marker
        # gets the UNDER-LOCK value — the TOCTOU guard.
        with (
            self._patched(),
            patch.object(main, '_lockfile_sig', side_effect=['s1', 's2']) as sig,
            patch.object(main, '_npm_install', return_value=True),
        ):
            main._ensure_clone_deps()
        self.assertEqual(sig.call_count, 2)
        with open(os.path.join(self.meta, 'root.sig')) as f:
            self.assertEqual(f.read(), 's2')

    def test_warm_marker_skips_install(self):
        os.makedirs(self.meta, exist_ok=True)
        os.makedirs(os.path.join(self.clone, 'node_modules'), exist_ok=True)
        with open(os.path.join(self.meta, 'root.sig'), 'w') as f:
            f.write(main._lockfile_sig(self.clone))
        with self._patched(), patch.object(main, '_npm_install') as install:
            main._ensure_clone_deps()
        install.assert_not_called()


if __name__ == '__main__':
    unittest.main()


class EnvelopeNeverOneShotsTests(unittest.TestCase):
    """EVIDENCE_THROUGH_PLAN §4: an EXT- envelope's contract is one trailered commit per
    mark, and the fast path's single `git add -A` commit would strand every mark's
    attribution at once — so the envelope refuses the one-shot before any model runs."""

    def test_ext_envelope_returns_none_before_any_model_call(self):
        from runner import fastpath

        with patch.object(fastpath, '_fast_path_prompt') as prompt:
            out = fastpath._run_fast_path(
                {'id': 'EXT-bld_abc123', 'title': 't', 'raw_markdown': 'x'}, '/nowhere', [], 'm'
            )
        self.assertIsNone(out)
        prompt.assert_not_called()

    def test_ordinary_ticket_still_reaches_the_prompt(self):
        from runner import fastpath

        with (
            patch.object(fastpath, '_fast_path_prompt', return_value='p') as prompt,
            patch.object(fastpath.main, 'run_model', side_effect=RuntimeError('stop here')),
        ):
            with self.assertRaises(RuntimeError):
                fastpath._run_fast_path(
                    {'id': 'S1-001', 'title': 't', 'raw_markdown': 'x'},
                    '/nowhere',
                    [],
                    'claude-haiku-4-5-20251001',
                )
        prompt.assert_called_once()
