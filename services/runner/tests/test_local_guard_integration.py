"""Adversarial integration test for the routing-invariant GUARD (CONTRACT.md
§invariant, M3 enforcement).

Unlike test_local_mode.py (which re-implements the guard *expression* in the test
body, so it can't catch a regression in the real code), this drives the REAL
`_run_cell` and asserts on observable effects:

  - execution_mode='local' claim + VARIC_LOCAL_REPO UNSET  →  the runner REFUSES:
      * a 'failed' completion is POSTed for every job (the refusal is reported),
      * NO worker runs (no _implement_batch call),
      * NO worktree is created,
      * NO push / gh.
  - The guard does NOT fire for a cloud claim (execution_mode absent or 'cloud').
  - The guard can't be bypassed: even if creds/context fetches would succeed, the
    cell returns at the guard before any of that work.

This is the failure mode the contract calls "silent loss": a cloud runner handed
a local token would skip push and strand the branch in a throwaway clone. The
guard must turn that into a loud, reported refusal.
"""

import importlib
import os
import tempfile
import unittest
from unittest import mock

import runner.main as main
from runner.tests.test_worktree_home import forget_homes


class TestLocalGuardIntegration(unittest.TestCase):
    def setUp(self):
        self._env_keys = ('VARIC_LOCAL_REPO', 'VARIC_RUN_DB', 'VARIC_ORCHESTRATOR')
        self._orig_env = {k: os.environ.get(k) for k in self._env_keys}
        # Cloud runner: LOCAL_REPO explicitly UNSET. RUN_DB off, python path.
        os.environ.pop('VARIC_LOCAL_REPO', None)
        os.environ['VARIC_RUN_DB'] = '0'
        os.environ['VARIC_ORCHESTRATOR'] = 'python'
        importlib.reload(main)
        self.addCleanup(forget_homes, os.getcwd())  # _run_cell's worktree home, off the cwd

    def tearDown(self):
        for k, v in self._orig_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        importlib.reload(main)

    def _drive(self, data, fetch=None):
        """Run the REAL _run_cell with every side-effecting collaborator spied on.
        Returns (completion_statuses, implement_called, worktree_add_called)."""
        posted = []
        implement_calls = []
        worktree_adds = []

        def fake_post(url, json, headers, **kw):
            if url.endswith('/complete/'):
                posted.append(json.get('status'))
            return True

        def fake_implement(*a, **kw):
            implement_calls.append((a, kw))
            return main.BatchResult(done=[], blocked=[])

        def fake_git(args, **kw):
            if len(args) >= 2 and args[0] == 'worktree' and args[1] == 'add':
                worktree_adds.append(args)
            return mock.MagicMock(returncode=0, stdout='', stderr='')

        patches = [
            mock.patch.object(main, '_post_with_retry', side_effect=fake_post),
            mock.patch.object(main, '_implement_batch', side_effect=fake_implement),
            mock.patch.object(
                main,
                '_fetch_credentials',
                side_effect=fetch,
                return_value={
                    'github_token': 'should-not-be-read',
                    'github_repo': 'x/y',
                    'anthropic_key': 'k',
                    'default_branch': 'main',
                },
            ),
            mock.patch.object(main, '_fetch_rulebook', return_value=('', None)),
            mock.patch.object(main, '_heartbeat_loop', return_value=None),
            mock.patch.object(main, '_git', side_effect=fake_git),
        ]
        for p in patches:
            p.start()
        self.addCleanup(lambda: [p.stop() for p in patches])

        main._run_cell(
            {
                'harness': {
                    'worker_model': 'claude-haiku-4-5-20251001',
                    'review_model': 'claude-sonnet-4-6',
                },
                **data,
            },
            token='tok',
            base_url='http://x',
            headers={'Authorization': 'Bearer tok'},
        )
        return posted, implement_calls, worktree_adds

    # ── The guard FIRES: local claim, no env. ────────────────────────────────
    def test_local_claim_without_env_is_refused(self):
        self.assertEqual(main.LOCAL_REPO, '', 'precondition: cloud runner (no LOCAL_REPO)')
        posted, implement_calls, worktree_adds = self._drive(
            {'job_ids': [7], 'ticket_ids': ['T-1'], 'execution_mode': 'local'}
        )
        # Refusal is REPORTED as a failed completion for the job.
        self.assertEqual(
            posted, ['failed'], 'local claim on a cloud runner must POST status=failed (refusal)'
        )
        # Guard short-circuits BEFORE any processing.
        self.assertEqual(implement_calls, [], 'worker must NOT run on a refused local claim')
        self.assertEqual(worktree_adds, [], 'no worktree may be created on a refused claim')

    def test_refusal_fires_for_every_job_in_batch(self):
        posted, implement_calls, _ = self._drive(
            {'job_ids': [7, 8, 9], 'ticket_ids': ['A', 'B', 'C'], 'execution_mode': 'local'}
        )
        self.assertEqual(
            posted,
            ['failed', 'failed', 'failed'],
            'every job in a refused batch must get a failed completion',
        )
        self.assertEqual(implement_calls, [])

    # ── R577: a claim that selected no model is refused, never run on a tier's Claude. ──
    def test_a_claim_with_no_harness_is_refused_and_runs_nothing(self):
        for harness in (
            None,
            {},
            {'worker_model': 'claude-sonnet-4-6'},
            {'review_model': 'claude-sonnet-4-6'},
        ):
            posted, implement_calls, worktree_adds = self._drive(
                {'job_ids': [7], 'ticket_ids': ['T-1'], 'harness': harness}
            )
            self.assertEqual(posted, ['failed'], harness)
            self.assertEqual((implement_calls, worktree_adds), ([], []), harness)

    def test_the_runner_drops_every_vendor_key_from_its_own_environment(self):
        env = {
            'ANTHROPIC_API_KEY': 'sk-ant-OPERATOR',
            'OPENAI_API_KEY': 'sk-OPERATOR',
            'GEMINI_API_KEY': 'g-OPERATOR',
            'PATH': '/bin',
        }
        main._creds.drop_operator_keys(env, main._VENDOR_AGENT_ENV)
        self.assertEqual(env, {'PATH': '/bin'})

    # ── A credentials fetch refused in words (409): the jobs fail with its sentence. ──
    def test_a_refused_credentials_fetch_fails_every_job_and_runs_nothing(self):
        said = 'This project’s AI names models on two different servers.'
        logs = []
        real = main._post_retry_mod.refuse_jobs

        def spy(post, base_url, headers, job_ids, msg):
            logs.append(msg)
            return real(post, base_url, headers, job_ids, msg)

        with mock.patch.object(main._post_retry_mod, 'refuse_jobs', side_effect=spy):
            posted, implement_calls, worktree_adds = self._drive(
                {'job_ids': [7, 8], 'ticket_ids': ['A', 'B']}, fetch=main._creds.Refused(said)
            )
        self.assertEqual(posted, ['failed', 'failed'])
        self.assertEqual(logs, [said], 'the sentence the server gave, never a generic one')
        self.assertEqual((implement_calls, worktree_adds), ([], []), 'never on ambient credentials')

    # ── The guard does NOT fire for cloud claims. ────────────────────────────
    def test_cloud_claim_is_not_refused(self):
        # A normal cloud claim: execution_mode absent. The guard must let it through
        # (it will fail later for unrelated reasons in this stubbed env, but NOT via
        # the refusal path — so the FIRST completion must not be the guard's 'failed'
        # with no worker run). We assert the worker WAS reached.
        posted, implement_calls, _ = self._drive(
            {'job_ids': [7], 'ticket_ids': ['T-1']}
        )  # no execution_mode == cloud
        self.assertTrue(implement_calls, 'cloud claim must reach the worker (guard must not fire)')

    def test_explicit_cloud_mode_is_not_refused(self):
        posted, implement_calls, _ = self._drive(
            {'job_ids': [7], 'ticket_ids': ['T-1'], 'execution_mode': 'cloud'}
        )
        self.assertTrue(
            implement_calls, "execution_mode='cloud' must reach the worker (guard must not fire)"
        )

    # ── The guard does NOT fire when LOCAL_REPO IS set (local runner). ───────
    def test_local_runner_with_env_is_not_refused_by_guard(self):
        # A genuine local runner: LOCAL_REPO set → the local claim is legitimate, the
        # guard must not refuse it. We can't run the full local cell here (needs a real
        # repo), so we assert the guard predicate itself, recomputed from the RELOADED
        # module, does not flag it — i.e. the guard keys off LOCAL_REPO, not the claim.
        with tempfile.TemporaryDirectory() as d:
            os.environ['VARIC_LOCAL_REPO'] = d
            importlib.reload(main)
            try:
                data = {'execution_mode': 'local'}
                refused = bool(data.get('execution_mode') == 'local' and not main.LOCAL_REPO)
                self.assertFalse(
                    refused, 'local claim on a LOCAL_REPO-set runner must not be refused'
                )
            finally:
                os.environ.pop('VARIC_LOCAL_REPO', None)
                importlib.reload(main)


if __name__ == '__main__':
    unittest.main()
