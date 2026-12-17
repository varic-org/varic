"""The claim→run→completion wiring for domain_tag and the recall-scoping claim fields.

test_domain_tag.py pins the bucketing FUNCTION. This file pins that the function is
actually reached: `_run_cell` must read `stream_name`/`domain_tag` off the claim, hand
them to the batch, and stamp the computed `domain_tag` onto every completion POST
Drives the REAL `_run_cell` with the
side-effecting collaborators spied on — same shape as test_local_guard_integration.
"""

import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

import runner.main as main
from runner.tests.test_worktree_home import forget_homes


class _CellHarness(unittest.TestCase):
    # Cloud runner, python orchestrator, no run DB. Patched as module attributes rather
    # than env + importlib.reload: a reload rebinds every class in runner.main, and any
    # test module that already imported one by name would then fail an isinstance check
    # against the new object (it bit test_handoff — 'd' sorts before 'h').
    def setUp(self):
        for name, value in (
            ('ORCHESTRATOR', 'python'),
            ('RUN_DB', '0'),
            ('LOCAL_REPO', ''),
            ('BASE_BRANCH', '0'),
        ):
            p = mock.patch.object(main, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(forget_homes, os.getcwd())  # _run_cell's worktree home, off the cwd

    def _drive(self, data, batch_files=None, done=('T-1',)):
        """Returns (completion_payloads, implement_kwargs)."""
        payloads = []
        implement_kwargs = []

        def fake_post(url, json, headers, **kw):
            if url.endswith('/complete/'):
                payloads.append(json)
            return True

        def fake_implement(*a, **kw):
            implement_kwargs.append(kw)
            return main.BatchResult(done=list(done), blocked=[], files=dict(batch_files or {}))

        patches = [
            mock.patch.object(main, '_post_with_retry', side_effect=fake_post),
            mock.patch.object(main, '_implement_batch', side_effect=fake_implement),
            mock.patch.object(main, '_fetch_credentials', return_value={}),
            mock.patch.object(main, '_fetch_rulebook', return_value=('', None)),
            mock.patch.object(main, '_heartbeat_loop', return_value=None),
            mock.patch.object(
                main,
                '_git',
                side_effect=lambda a, **k: mock.MagicMock(returncode=0, stdout='', stderr=''),
            ),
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
        return payloads, implement_kwargs


class TestCompletionStampsDomainTag(_CellHarness):
    def test_touched_paths_become_the_completion_domain_tag(self):
        payloads, _ = self._drive(
            {'job_ids': [7], 'ticket_ids': ['T-1']},
            batch_files={'T-1': ['services/runner/main.py', 'services/runner/test_x.py']},
        )
        self.assertEqual([p['domain_tag'] for p in payloads], ['runner'])

    def test_each_job_gets_its_own_tickets_tag(self):
        """job_ids[i] owns ticket_ids[i] — the tags must not be shared across the batch."""
        payloads, _ = self._drive(
            {'job_ids': [7, 8], 'ticket_ids': ['T-1', 'T-2']},
            batch_files={'T-1': ['apps/frontend/a.tsx'], 'T-2': ['services/backend/b.py']},
            done=('T-1', 'T-2'),
        )
        self.assertEqual([p['domain_tag'] for p in payloads], ['frontend', 'backend'])

    def test_field_is_always_present_even_with_no_touched_files(self):
        """A blocked/file-less ticket sends '' — the field is never omitted and never guessed."""
        payloads, _ = self._drive({'job_ids': [7], 'ticket_ids': ['T-1']}, batch_files={})
        self.assertEqual([p['domain_tag'] for p in payloads], [''])

    def test_mixed_reaches_the_payload(self):
        payloads, _ = self._drive(
            {'job_ids': [7], 'ticket_ids': ['T-1']},
            batch_files={'T-1': ['apps/frontend/a.tsx', 'services/backend/b.py']},
        )
        self.assertEqual(payloads[0]['domain_tag'], 'mixed')

    def test_stamping_does_not_disturb_the_rest_of_the_payload(self):
        """status is still the first-class field ('done' with the stubbed git reporting no
        commits: its one ticket ended done, so the job needed nothing -- nochange.job_status)
        — domain_tag rides alongside it, never replaces it."""
        payloads, _ = self._drive(
            {'job_ids': [7], 'ticket_ids': ['T-1']}, batch_files={'T-1': ['docs/a.md']}
        )
        self.assertEqual(payloads[0]['status'], 'done')
        self.assertEqual(payloads[0]['domain_tag'], 'docs')


class TestClaimFieldsReachTheBatch(_CellHarness):
    def test_claim_stream_name_and_domain_tag_are_threaded_through(self):
        _, kwargs = self._drive(
            {
                'job_ids': [7],
                'ticket_ids': ['T-1'],
                'stream_name': 'Checkout Revamp',
                'domain_tag': 'frontend',
            }
        )
        self.assertEqual(kwargs[0]['stream_name'], 'Checkout Revamp')
        self.assertEqual(kwargs[0]['claim_domain_tag'], 'frontend')

    def test_older_control_plane_without_the_fields_sends_empty_strings(self):
        """Fail-soft: a claim missing both fields must behave exactly as before."""
        _, kwargs = self._drive({'job_ids': [7], 'ticket_ids': ['T-1']})
        self.assertEqual(kwargs[0]['stream_name'], '')
        self.assertEqual(kwargs[0]['claim_domain_tag'], '')

    def test_null_claim_fields_are_coerced_to_empty_strings(self):
        """A control plane sending JSON null must not put None into the tag pipeline."""
        _, kwargs = self._drive(
            {'job_ids': [7], 'ticket_ids': ['T-1'], 'stream_name': None, 'domain_tag': None}
        )
        self.assertEqual(kwargs[0]['stream_name'], '')
        self.assertEqual(kwargs[0]['claim_domain_tag'], '')


if __name__ == '__main__':
    unittest.main()
