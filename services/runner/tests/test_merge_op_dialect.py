"""The merge-op cell must obey the project's provider, and say so when it cannot.

Three defects at one call site, all invisible to the merge mechanics in
`test_streams_merge.py` because that suite injects a fake resolver and never reaches
dispatch:

  * the conflict resolver ran ANTHROPIC whatever the project selected, because
    `mergeops._claude_resolve_file` defaulted its model to a Claude constant and the
    cell passed none (now: no harness model, no resolver -- the user is asked);
  * the cell's bare `except Exception` turned `NoProjectCredential` — a specific,
    actionable refusal naming the missing vendor — into `{'outcome': 'failed', 'note':
    "NoProjectCredential(...)"}`, so a Gemini project was told its MERGE broke;
  * the resolver handed the prompt to `stdin_input` only, which is a claude-dialect
    channel (`claude -p` reads it) — covered next door in `test_dispatch_sites.py`.

No network, no real CLI. Run:
    cd services && python3 -m unittest runner.tests.test_merge_op_dialect
"""

import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from runner import main  # noqa: E402

SYNC = {'stream_id': 7, 'op': 'sync', 'base_branch': 'runner/stream-7', 'default_branch': 'main'}


class _MergeCellCase(unittest.TestCase):
    """Drives the real `_run_merge_op_cell` with git and the network stubbed out."""

    def setUp(self):
        self.posted = []
        ok = mock.MagicMock(returncode=0, stdout='', stderr='')
        for target, new in (
            ('runner.mergecell.subprocess.run', mock.MagicMock(return_value=ok)),
            ('runner.main._fetch_credentials', mock.MagicMock(return_value={'provider_keys': {}})),
            ('runner.main._resolve_default_target', mock.MagicMock(return_value='main')),
            ('runner.main._build_test_gate', mock.MagicMock(return_value=(True, ''))),
            ('runner.main._post_merge_op_result', lambda *a: self.posted.append(a[-1])),
        ):
            p = mock.patch(target, new)
            p.start()
            self.addCleanup(p.stop)

    def _run(self, data=None):
        import runner.mergecell as mergecell

        mergecell._run_merge_op_cell({**SYNC, **(data or {})}, 'tok', 'https://api.test', {})


class CredentialRefusalTest(_MergeCellCase):
    def test_the_refusal_reaches_the_user_with_its_own_message(self):
        """`NoProjectCredential` names the missing vendor and tells the user where to
        connect it. Swallowed by the cell's blanket handler it became a repr of an
        exception class, attached to an outcome that blames the merge."""
        refusal = main.NoProjectCredential(
            'this project has no google credential — gemini-4-hydrogen runs on the '
            "pi CLI, which needs that vendor's API key."
        )
        with mock.patch('runner.main._git_sync_branch', side_effect=refusal):
            self._run()
        self.assertEqual(len(self.posted), 1)
        note = self.posted[0]['note']
        self.assertIn('no google credential', note)
        self.assertNotIn('NoProjectCredential(', note)

    def test_an_unrelated_failure_still_reports_generically(self):
        """The blanket handler stays — only the credential case is lifted out of it."""
        with mock.patch('runner.main._git_sync_branch', side_effect=RuntimeError('git exploded')):
            self._run()
        self.assertEqual(self.posted[0]['outcome'], 'failed')
        self.assertIn('git exploded', self.posted[0]['note'])


class ResolverModelTest(_MergeCellCase):
    """Which model resolves a conflict is the project's choice, not a constant."""

    def _resolver_model(self, data=None):
        seen = {}

        def sync(wt_dir, target_ref, resolver, user_owned=False):
            resolver('a.py', 'base', 'tgt', 'conf')
            return {'outcome': 'synced'}

        def resolve(*args, **kwargs):
            seen['model'] = kwargs.get('model')
            return {'content': 'x', 'detail': '', 'options': [], 'confidence': 'clean'}

        with (
            mock.patch('runner.main._git_sync_branch', side_effect=sync),
            mock.patch('runner.main._claude_resolve_file', side_effect=resolve),
        ):
            self._run(data)
        return seen.get('model')

    def test_the_harness_model_is_used_not_the_anthropic_constant(self):
        self.assertEqual(
            self._resolver_model({'harness': {'review_model': 'gemini-4-hydrogen'}}),
            'gemini-4-hydrogen',
        )

    def test_no_harness_runs_no_model_and_asks_the_user_why(self):
        for data in (None, {'harness': None}, {'harness': {'worker_model': 'gpt-6.2-sol'}}):
            outcomes = []

            def sync(wt_dir, target_ref, resolver, user_owned=False, outcomes=outcomes):
                outcomes.append(resolver('a.py', 'base', 'tgt', 'conf'))
                return {'outcome': 'conflict'}

            with (
                mock.patch('runner.main._git_sync_branch', side_effect=sync),
                mock.patch('runner.main.run_model') as run_model,
            ):
                self._run(data)
            run_model.assert_not_called()
            self.assertEqual(outcomes[0]['confidence'], 'ask')
            self.assertIn('No AI chosen for this project', outcomes[0]['detail'])


if __name__ == '__main__':
    unittest.main()
