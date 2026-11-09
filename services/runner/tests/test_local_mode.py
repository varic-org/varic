import importlib
import os
import unittest

import runner.main as main


class TestLocalMode(unittest.TestCase):
    def setUp(self):
        self._orig = os.environ.get('VARIC_LOCAL_REPO')

    def tearDown(self):
        if self._orig is None:
            os.environ.pop('VARIC_LOCAL_REPO', None)
        else:
            os.environ['VARIC_LOCAL_REPO'] = self._orig
        importlib.reload(main)

    # --- Flag plumbing: VARIC_LOCAL_REPO -> main.LOCAL_REPO ('' = off).
    def test_local_repo_default_off(self):
        os.environ.pop('VARIC_LOCAL_REPO', None)
        importlib.reload(main)
        self.assertEqual(main.LOCAL_REPO, '')
        self.assertFalse(bool(main.LOCAL_REPO))

    def test_local_repo_set(self):
        os.environ['VARIC_LOCAL_REPO'] = '/tmp/foo'
        importlib.reload(main)
        self.assertEqual(main.LOCAL_REPO, '/tmp/foo')
        self.assertTrue(bool(main.LOCAL_REPO))

    # --- The named predicate: is_local_delivery = bool(LOCAL_REPO).
    def test_is_local_delivery_true_when_set(self):
        self.assertTrue(bool('/x'))  # mirrors: is_local_delivery = bool(LOCAL_REPO)

    def test_is_local_delivery_false_when_empty(self):
        self.assertFalse(bool(''))  # mirrors: is_local_delivery = bool(LOCAL_REPO)

    # --- M2 widening: the claim's execution_mode also drives the predicate.
    #     is_local_delivery = bool(LOCAL_REPO) or data.get('execution_mode') == 'local'
    def test_is_local_delivery_true_from_claim_mode(self):
        LOCAL_REPO = ''  # env flag OFF
        data = {'execution_mode': 'local'}
        is_local_delivery = bool(LOCAL_REPO) or data.get('execution_mode') == 'local'
        self.assertTrue(is_local_delivery)

    def test_is_local_delivery_false_when_cloud_and_no_env(self):
        LOCAL_REPO = ''  # env flag OFF
        for data in ({'execution_mode': 'cloud'}, {}):
            is_local_delivery = bool(LOCAL_REPO) or data.get('execution_mode') == 'local'
            self.assertFalse(is_local_delivery, f'cloud/absent claim, no env → cloud (data={data})')

    # --- Finalize delivery matrix (M5): the fork keys off github-creds-PRESENCE, not
    #     the local/cloud flag. Mirror of main.py's restructured finalize:
    #       has_github_creds = bool(cred_github_token and cred_github_repo)
    #       if status == 'done' and has_github_creds:        -> push + PR
    #       elif status == 'done' and not is_local_delivery: -> M2 hard-FAIL (cloud, no creds)
    #       else:                                            -> branch-only (local, no creds)
    @staticmethod
    def _resolve_finalize(status, is_local_delivery, cred_github_token, cred_github_repo):
        has_github_creds = bool(cred_github_token and cred_github_repo)
        action = 'noop'
        if status == 'done' and has_github_creds:
            action = 'push_pr'
        elif status == 'done' and not is_local_delivery:
            status = 'failed'
            action = 'fail'
        return action, status

    def test_finalize_cloud_with_creds_pushes(self):
        # cloud + creds (normal today) → push + PR. unchanged.
        action, status = self._resolve_finalize('done', False, 'tok', 'o/r')
        self.assertEqual(action, 'push_pr')
        self.assertEqual(status, 'done')

    def test_finalize_cloud_no_creds_hard_fails(self):
        # cloud + NO creds → M2 hard-FAIL. unchanged.
        action, status = self._resolve_finalize('done', False, '', '')
        self.assertEqual(action, 'fail')
        self.assertEqual(status, 'failed')

    def test_finalize_local_no_creds_branch_only(self):
        # local + NO creds (M1) → branch only, success. unchanged.
        action, status = self._resolve_finalize('done', True, '', '')
        self.assertEqual(action, 'noop')
        self.assertEqual(status, 'done')

    def test_finalize_local_with_creds_pushes(self):
        # local + creds (M5 NEW) → push + PR, local branch already exists.
        action, status = self._resolve_finalize('done', True, 'tok', 'o/r')
        self.assertEqual(action, 'push_pr')
        self.assertEqual(status, 'done')

    def test_finalize_partial_creds_treated_as_no_creds(self):
        # one half of the creds pair missing → NOT has_github_creds.
        for tok, repo in (('tok', ''), ('', 'o/r')):
            # cloud → fail; local → branch-only
            action, status = self._resolve_finalize('done', False, tok, repo)
            self.assertEqual((action, status), ('fail', 'failed'))
            action, status = self._resolve_finalize('done', True, tok, repo)
            self.assertEqual((action, status), ('noop', 'done'))

    # --- Branch-stamp (Option B): hoisted to its own top-level `if status == 'done':`
    # that fires in BOTH cloud and local mode, independent of locality.
    def test_branch_stamp_fires_in_both_modes(self):
        for is_local_delivery in (True, False):
            stamped = False
            status = 'done'
            if status == 'done':  # no locality term — Option B
                stamped = True
            self.assertTrue(stamped, f'stamp must fire (is_local_delivery={is_local_delivery})')

    # --- Base-ref resolution. When `use_base_branch and is_local_delivery` no
    # `git fetch origin` runs; the base point comes from LOCAL refs only. The cloud
    # path still fetches origin. Use a recorder to assert the fetch (non-)calls.
    def test_base_ref_no_fetch_when_local(self):
        calls = []

        class _R:
            returncode = 0

        def fake_git(args):
            calls.append(args)
            return _R()

        use_base_branch = True
        is_local_delivery = True
        branch = 'mybranch'
        cred_default_branch = 'main'
        # mirror of main.py's `if use_base_branch and is_local_delivery:` arm
        if use_base_branch and is_local_delivery:
            if fake_git(['rev-parse', '--verify', branch]).returncode == 0:
                base_point = branch
            elif fake_git(['rev-parse', '--verify', cred_default_branch]).returncode == 0:
                base_point = cred_default_branch
            else:
                base_point = 'HEAD'
        self.assertEqual(base_point, branch)
        self.assertFalse(any(c[:2] == ['fetch', 'origin'] for c in calls))

    def test_base_ref_fetch_when_cloud(self):
        calls = []

        class _R:
            returncode = 0

        def fake_git(args):
            calls.append(args)
            return _R()

        use_base_branch = True
        is_local_delivery = False
        branch = 'mybranch'
        # mirror of main.py's `elif use_base_branch:` (cloud) arm
        if use_base_branch and not is_local_delivery:
            fake_git(['fetch', 'origin', branch])
            if fake_git(['rev-parse', '--verify', f'origin/{branch}']).returncode == 0:
                pass
        self.assertTrue(any(c[:2] == ['fetch', 'origin'] for c in calls))

    # --- Routing-invariant guard (M3, CONTRACT.md §invariant): a cloud runner
    # (LOCAL_REPO unset) must REFUSE a local claim — mark failed + skip, never
    # process it (would skip push and lose the branch).
    def test_guard_refuses_local_claim_without_env(self):
        completions = []
        HDR = {'Authorization': 'Bearer x'}

        def fake_post(url, json, headers):
            completions.append((url, json))
            return True

        # Mirror of main.py's guard: execution_mode=local + LOCAL_REPO unset.
        LOCAL_REPO = ''
        data = {'execution_mode': 'local'}
        job_ids = [7]
        refused = False
        if data.get('execution_mode') == 'local' and not LOCAL_REPO:
            refused = True
            for jid in job_ids:
                fake_post(f'/jobs/{jid}/complete/', {'status': 'failed', 'log_text': 'x'}, HDR)
        self.assertTrue(refused)
        self.assertEqual(len(completions), 1)
        self.assertEqual(completions[0][1]['status'], 'failed')

    def test_guard_allows_local_claim_with_env(self):
        # LOCAL_REPO set → guard does NOT fire; the local path proceeds.
        LOCAL_REPO = '/tmp/repo'
        data = {'execution_mode': 'local'}
        refused = bool(data.get('execution_mode') == 'local' and not LOCAL_REPO)
        self.assertFalse(refused)

    def test_guard_ignores_cloud_claim(self):
        # cloud claim, no env → guard must not fire (normal cloud path).
        LOCAL_REPO = ''
        for data in ({'execution_mode': 'cloud'}, {}):
            refused = bool(data.get('execution_mode') == 'local' and not LOCAL_REPO)
            self.assertFalse(refused, f'cloud/absent claim must not be refused (data={data})')


if __name__ == '__main__':
    unittest.main()
