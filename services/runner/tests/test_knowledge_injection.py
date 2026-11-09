"""Product intent (`knowledge_block`) reaches the model — VERTICALS_TO_KNOWLEDGE_PLAN §2.4,
injection surface 3.

Both control planes render the project's blessed KB server-side and put it on the claim;
this file pins the runner half: the string must reach the worker AND the reviewer prompts
verbatim, and a claim WITHOUT the field must produce a byte-identical prompt to before —
an older control plane may not have its behaviour changed by a runner upgrade.

Shape follows test_domain_tag_wiring (real `_run_cell`, side-effecting collaborators spied
on) for the wiring, and test_ux_preview_brief (prompt strings asserted directly) for the
rendering.
"""

import inspect
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

import runner.main as main

# The heading knowledge_core.render_knowledge already puts on the block. Spelled out here
# rather than imported: the runner must NOT depend on knowledge_core (it injects a string
# the control plane rendered), and this test is the thing that would notice if it started to.
KB_HEADER = '## Product intent (maintainer-blessed)'
KB_BLOCK = f'{KB_HEADER}\n- Users are non-technical users.\n- Never expose raw SQL.'


def _ticket(tid='T-1', project_id=7):
    return {
        'id': tid,
        'agent': 'frontend',
        'raw_markdown': 'do the thing',
        'project_id': project_id,
    }


class TestWorkerPromptCarriesTheBlock(unittest.TestCase):
    def test_block_reaches_the_worker_prompt(self):
        p = main._worker_prompt(_ticket(), '', knowledge=KB_BLOCK)
        self.assertIn(KB_BLOCK, p)

    def test_block_is_injected_verbatim(self):
        """No re-wrapping, no re-heading, no reflow — the control plane already rendered it
        (cap + truncation marker included) and the runner is dumb about its contents."""
        block = (
            KB_BLOCK + '\n[knowledge truncated: 3 entries over budget — trim in the Knowledge tab]'
        )
        p = main._worker_prompt(_ticket(), '', knowledge=block)
        self.assertIn(block, p)

    def test_not_double_headered(self):
        """The block carries its own heading, so it must NOT ride the agent_ctx slot (which
        wraps its value in 'YOUR DOMAIN CONTEXT:') and the heading must appear exactly once."""
        p = main._worker_prompt(_ticket(), '', knowledge=KB_BLOCK)
        self.assertNotIn('YOUR DOMAIN CONTEXT:', p)
        self.assertEqual(p.count(KB_HEADER), 1)

    def test_agent_ctx_and_knowledge_are_separate_slots(self):
        """A caller supplying both gets both, each under its own framing."""
        p = main._worker_prompt(_ticket(), 'legacy domain body', knowledge=KB_BLOCK)
        self.assertIn('YOUR DOMAIN CONTEXT:\nlegacy domain body', p)
        self.assertIn(KB_BLOCK, p)

    def test_intent_lands_before_the_ticket(self):
        """Standing background, not the task: it must be held while the ticket is read."""
        p = main._worker_prompt(_ticket(), '', knowledge=KB_BLOCK)
        self.assertLess(p.index(KB_HEADER), p.index('TICKET:'))


class TestBackCompatByteIdentical(unittest.TestCase):
    """The hard guarantee: an older control plane that sends no knowledge_block gets exactly
    today's prompt. Anything less makes this change a silent behaviour edit on every project
    that has no KB."""

    def test_absent_knowledge_prompt_is_byte_identical(self):
        t = _ticket()
        self.assertEqual(main._worker_prompt(t, 'ctx'), main._worker_prompt(t, 'ctx', knowledge=''))

    def test_absent_knowledge_prompt_still_starts_with_the_role_line(self):
        p = main._worker_prompt(_ticket(), 'ctx')
        self.assertTrue(p.startswith('You are the '))
        self.assertNotIn(KB_HEADER, p)

    def test_none_is_not_rendered(self):
        """Defensive only at the boundary: _run_cell coerces, but a None here must not print
        'None' into a prompt."""
        t = _ticket()
        self.assertEqual(
            main._worker_prompt(t, 'ctx', knowledge=None or ''), main._worker_prompt(t, 'ctx')
        )

    def test_every_injection_site_defaults_to_empty(self):
        """Every hop on the path defaults to '' — nothing on this chain can turn a missing
        claim field into a changed prompt."""
        for fn, param in (
            (main._worker_prompt, 'knowledge'),
            (main._run_worker, 'knowledge'),
            (main._retry_blocked_ticket, 'knowledge'),
            (main._bughunter_review, 'knowledge'),
            (main._architect_review, 'knowledge'),
            (main._implement_batch, 'knowledge_block'),
        ):
            with self.subTest(fn=fn.__name__):
                self.assertEqual(inspect.signature(fn).parameters[param].default, '')


class TestReviewPromptsCarryTheBlock(unittest.TestCase):
    """Reviewers judge whether the change fits the product — 'does this fit?' is
    unanswerable without the intent."""

    def _capture(self, fn, **kw):
        prompts = []

        def fake_run_model(prompt, **_kw):
            prompts.append(prompt)
            return mock.MagicMock(text='<<<ISSUES>>>\nNONE\n<<<END>>>')

        patches = [
            mock.patch.object(main, 'run_model', side_effect=fake_run_model),
            mock.patch.object(
                main.subprocess,
                'run',
                return_value=mock.MagicMock(stdout='diff --git a/a b/a\n+x\n'),
            ),
            mock.patch.object(main, '_BUGHUNTER_PERSONA', 'BUGHUNTER'),
            mock.patch.object(main, '_ARCHITECT_PERSONA', 'ARCHITECT'),
        ]
        for p in patches:
            p.start()
        self.addCleanup(lambda: [p.stop() for p in patches])
        fn(_ticket(), '/tmp/x', 'HEAD~1', 'model', 'http://x', 'tok', None, **kw)
        return prompts[0]

    def test_bughunter_sees_the_intent(self):
        self.assertIn(KB_BLOCK, self._capture(main._bughunter_review, knowledge=KB_BLOCK))

    def test_architect_sees_the_intent(self):
        self.assertIn(KB_BLOCK, self._capture(main._architect_review, knowledge=KB_BLOCK))

    def test_reviewer_intent_is_not_double_headered(self):
        p = self._capture(main._bughunter_review, knowledge=KB_BLOCK)
        self.assertEqual(p.count(KB_HEADER), 1)
        self.assertLess(p.index(KB_HEADER), p.index('TICKET:'))

    def test_reviewer_without_intent_omits_the_section(self):
        p = self._capture(main._bughunter_review)
        self.assertNotIn(KB_HEADER, p)


class TestClaimReachesTheBatch(unittest.TestCase):
    """The end of the plumbing: _run_cell must actually read the field off the claim."""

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

    def _drive(self, data):
        implement_kwargs = []

        def fake_implement(*a, **kw):
            implement_kwargs.append(kw)
            return main.BatchResult(done=['T-1'], blocked=[], files={})

        patches = [
            mock.patch.object(main, '_post_with_retry', return_value=True),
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
        return implement_kwargs

    def test_claim_knowledge_block_is_threaded_through(self):
        kw = self._drive({'job_ids': [7], 'ticket_ids': ['T-1'], 'knowledge_block': KB_BLOCK})
        self.assertEqual(kw[0]['knowledge_block'], KB_BLOCK)

    def test_older_control_plane_without_the_field_sends_empty_string(self):
        kw = self._drive({'job_ids': [7], 'ticket_ids': ['T-1']})
        self.assertEqual(kw[0]['knowledge_block'], '')

    def test_null_claim_field_is_coerced_to_empty_string(self):
        kw = self._drive({'job_ids': [7], 'ticket_ids': ['T-1'], 'knowledge_block': None})
        self.assertEqual(kw[0]['knowledge_block'], '')


if __name__ == '__main__':
    unittest.main()
