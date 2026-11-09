"""Chat modes v1, CLOUD plane — Build, and the bytes it approved (§7).

Council precondition #3: the plan stays editable AFTER Build on purpose, which is exactly why
the approved bytes must be frozen at the press. The chain this module walks end to end:

  1. **Build stamps provenance and snapshots** — plan id and revision round-trip on every
     ticket, so a caller that sent them to an older plane KNOWS they went nowhere.
  2. **The claim carries the approved block** — and when provenance does not verify, NO block
     at all rather than the current bytes. The guard fails CLOSED; one wrong plan is worse
     than no plan.
  3. **The runner injects it verbatim** — it never fetches a plan, never re-derives one, and
     never re-heads the block it is handed.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_chat_modes_build
"""

import json
import sys
import unittest

from django.contrib.auth.models import User
from django.test import Client, TestCase

from .. import plans as plans_mod
from ..api import RUNNER_PLAN_BLOCK, _claimed_plan_block, _extraction_system_prompt
from ..factories import mkproject
from ..harness.chat_modes import _SERVICES, _conv, _plan
from ..models import DevToolsTicket, Run, RunJob, RunnerToken


# ───────────────────────── §7: Build + provenance ────────────────────────────
class BuildProvenanceTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('maintainer', 'f@t.com', 'pw')
        self.other = User.objects.create_user('mate', 'mate@t.com', 'pw')
        self.project = mkproject(name='P', owner=self.user, github_repo='o/r')
        self.conversation = _conv(self.project, self.user)
        self.plan = _plan(self.project, self.conversation, content='THE APPROVED PLAN')
        self.client = Client()
        self.client.force_login(self.user)

    def _build(self, plan_id=None, what='do the thing'):
        return self.client.post(
            f'/api/devtools/tickets/batch/?project_id={self.project.id}',
            data=json.dumps(
                {
                    'conversation_id': str(self.conversation.id),
                    'plan_id': self.plan.message_id if plan_id is None else plan_id,
                    'tickets': [
                        {
                            'what_to_do': what,
                            'acceptance_criteria': ['a'],
                            'prerequisites': [],
                            'notes': '',
                        }
                    ],
                }
            ),
            content_type='application/json',
        )

    def test_build_stamps_provenance_on_every_ticket_and_snapshots_the_bytes(self):
        resp = self._build()
        self.assertEqual(resp.status_code, 200)
        rows = resp.json()
        # ROUND-TRIPPED, not merely stored (council precondition #4): a caller that sends
        # plan_id to an older plane sees these absent and KNOWS its provenance went nowhere.
        self.assertEqual(rows[0]['plan_id'], self.plan.message_id)
        self.assertEqual(rows[0]['built_from_revision'], 1)
        plan = plans_mod.read_plan(self.project, self.plan.message_id)
        self.assertIsNotNone(plan.built_at)
        self.assertEqual(plan.built_revision, 1)
        self.assertEqual(plan.built_content, 'THE APPROVED PLAN')

    def test_a_second_build_press_409s_naming_the_tickets_the_winner_created(self):
        first = self._build()
        self.assertEqual(first.status_code, 200)
        second = self._build(what='do it again')
        self.assertEqual(second.status_code, 409)
        detail = second.json()['detail']
        self.assertIn('already been built', detail['error'])
        self.assertEqual(detail['tickets'], [r['id'] for r in first.json()])
        # And no second silent batch off the same plan.
        self.assertEqual(DevToolsTicket.objects.count(), 1)

    def test_an_unknown_plan_id_is_a_404_not_a_silent_drop(self):
        """A caller that asked for provenance and got tickets without it would have no way
        to tell."""
        resp = self._build(plan_id='00000000-0000-0000-0000-000000000000')
        self.assertEqual(resp.status_code, 404)
        self.assertEqual(DevToolsTicket.objects.count(), 0)

    def test_no_plan_id_is_an_ordinary_extraction(self):
        resp = self._build(plan_id='')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()[0]['plan_id'], '')
        self.assertIsNone(resp.json()[0]['built_from_revision'])
        self.assertIsNone(plans_mod.read_plan(self.project, self.plan.message_id).built_at)

    def test_the_snapshot_freezes_at_build_so_a_later_edit_cannot_reach_the_runner(self):
        """Council precondition #3, stated as a test. The plan stays editable after Build
        ON PURPOSE — which is exactly why the approved bytes must be frozen."""
        self._build()
        plans_mod.write_plan(
            self.project,
            self.plan.message_id,
            'SNEAKY POST-APPROVAL EDIT',
            base_revision=1,
            user=self.other,
        )
        plan = plans_mod.read_plan(self.project, self.plan.message_id)
        self.assertEqual(plan.content, 'SNEAKY POST-APPROVAL EDIT')
        self.assertEqual(plans_mod.approved_bytes(plan, 1), 'THE APPROVED PLAN')

    def test_approved_bytes_refuses_a_revision_that_does_not_match(self):
        """It returns '' — never the current content. Falling back to 'the plan as it stands
        now' is precisely the failure this exists to prevent."""
        self._build()
        plan = plans_mod.read_plan(self.project, self.plan.message_id)
        self.assertEqual(plans_mod.approved_bytes(plan, 99), '')
        self.assertEqual(plans_mod.approved_bytes(plan, None), '')
        self.assertEqual(plans_mod.approved_bytes(None, 1), '')

    def test_extraction_prepends_the_plan_as_authoritative(self):
        """The transcript still contains the model's first draft, so the prepend must SAY it
        supersedes that copy — otherwise the stale version wins exactly when the pane has
        been used for its purpose."""
        prompt = _extraction_system_prompt(self.project, self.conversation, self.plan.message_id)
        self.assertTrue(prompt.startswith('=== THE PLAN (authoritative) ==='))
        self.assertIn('THE APPROVED PLAN', prompt)
        self.assertIn('SUPERSEDE any earlier version', prompt)
        # The "raw JSON array only" instruction still has to be the LAST thing read.
        self.assertTrue(prompt.rstrip().endswith('No markdown, no explanation, no code fences.'))

    def test_extraction_without_a_plan_is_byte_identical(self):
        self.assertEqual(
            _extraction_system_prompt(self.project, self.conversation, ''),
            _extraction_system_prompt(self.project, self.conversation, None),
        )
        self.assertNotIn(
            'THE PLAN (authoritative)',
            _extraction_system_prompt(self.project, self.conversation, ''),
        )

    def test_extraction_reads_the_users_edits_not_the_draft(self):
        plans_mod.write_plan(
            self.project,
            self.plan.message_id,
            'EDITED IN THE PANE',
            base_revision=1,
            user=self.user,
        )
        prompt = _extraction_system_prompt(self.project, self.conversation, self.plan.message_id)
        self.assertIn('EDITED IN THE PANE', prompt)
        self.assertNotIn('THE APPROVED PLAN', prompt)


# ───────────────── §7: the claim carries the approved bytes ──────────────────
class ClaimPlanBlockTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('maintainer', 'f@t.com', 'pw')
        self.project = mkproject(name='P', owner=self.user, github_repo='o/r')
        self.conversation = _conv(self.project, self.user)
        self.token = RunnerToken.objects.create(project=self.project)
        self.plan = _plan(self.project, self.conversation, content='THE APPROVED PLAN')

    def _ticket(self, tid, **kw):
        return DevToolsTicket.objects.create(
            id=tid,
            project=self.project,
            owner=self.user,
            status='queued',
            what_to_do='do',
            acceptance_criteria=['a'],
            **kw,
        )

    def _built(self):
        plans_mod.stamp_built(self.project, self.plan.message_id, 1)

    def _claim(self, path='/api/devtools/runner/next-job/'):
        return self.client.get(path, HTTP_AUTHORIZATION=f'Bearer {self.token.token}')

    def _reset(self):
        Run.objects.all().delete()
        RunJob.objects.all().delete()
        DevToolsTicket.objects.all().update(status='queued')

    def test_a_built_ticket_claims_the_approved_plan_as_a_self_headed_block(self):
        self._built()
        self._ticket('T-1', plan_id=self.plan.message_id, built_from_revision=1)
        for path in ('/api/devtools/runner/next-job/', '/api/devtools/runner/next-job-v2/'):
            with self.subTest(path=path):
                self._reset()
                body = self._claim(path).json()
                self.assertIn('THE APPROVED PLAN', body['plan_block'])
                # Self-headed: the runner injects it verbatim and must not re-wrap it.
                self.assertTrue(body['plan_block'].startswith('## The approved plan'))
                self.assertIn('the TICKET wins', body['plan_block'])
                # Additive: the fields that were already there are unchanged.
                self.assertEqual(body['contract_version'], 3)

    def test_an_ordinary_ticket_claims_an_empty_block(self):
        self._ticket('T-1')
        self.assertEqual(self._claim().json()['plan_block'], '')

    def test_a_revision_mismatch_ships_NO_block_rather_than_the_current_bytes(self):
        """The provenance guard fails CLOSED. Substituting post-approval edits would be the
        exact bug the snapshot exists to prevent, and nothing downstream could tell."""
        self._built()
        self._ticket('T-1', plan_id=self.plan.message_id, built_from_revision=99)
        with self.assertLogs('varic.devtools', level='ERROR') as logs:
            body = self._claim().json()
        self.assertEqual(body['plan_block'], '')
        self.assertIn('PROVENANCE MISMATCH', '\n'.join(logs.output))

    def test_a_batch_spanning_two_plans_ships_NO_block(self):
        """One wrong plan is worse than no plan — the _claimed_stream_name precedent."""
        self._built()
        second = _plan(self.project, self.conversation, content='ANOTHER PLAN')
        plans_mod.stamp_built(self.project, second.message_id, 1)
        self._ticket('T-1', plan_id=self.plan.message_id, built_from_revision=1)
        self._ticket('T-2', plan_id=second.message_id, built_from_revision=1)
        tickets = list(DevToolsTicket.objects.all())
        with self.assertLogs('varic.devtools', level='WARNING'):
            self.assertEqual(_claimed_plan_block(self.project, tickets), '')

    def test_an_unbuilt_plan_ships_nothing(self):
        """`built_content` is only written by stamp_built. A ticket pointing at a plan that
        was never built has no approved bytes to run, by definition."""
        self._ticket('T-1', plan_id=self.plan.message_id, built_from_revision=1)
        with self.assertLogs('varic.devtools', level='ERROR'):
            self.assertEqual(self._claim().json()['plan_block'], '')


# ─────────────────── the runner injects it, verbatim ─────────────────────────
class RunnerInjectionTest(TestCase):
    """The runner stays DUMB: it never fetches a plan, never re-derives one, and never
    re-heads the block it is handed."""

    @staticmethod
    def _worker_prompt(**kw):
        sys.path.insert(0, str(_SERVICES))
        from runner.main import _worker_prompt

        return _worker_prompt(
            {'id': 'T-1', 'agent': 'domain expert', 'raw_markdown': 'THE TICKET BODY'}, '', **kw
        )

    def test_the_block_lands_verbatim_and_after_the_ticket(self):
        block = RUNNER_PLAN_BLOCK.format(revision=3, plan='THE APPROVED PLAN')
        prompt = self._worker_prompt(plan=block)
        self.assertIn(block, prompt)
        # AFTER the ticket, deliberately: the plan is why the ticket exists, not what to do.
        self.assertLess(prompt.index('THE TICKET BODY'), prompt.index('THE APPROVED PLAN'))

    def test_no_plan_means_a_byte_identical_prompt(self):
        self.assertEqual(self._worker_prompt(plan=''), self._worker_prompt())

    def test_the_block_is_not_double_headed(self):
        block = RUNNER_PLAN_BLOCK.format(revision=1, plan='p')
        self.assertEqual(self._worker_prompt(plan=block).count('## The approved plan'), 1)

    def test_knowledge_and_plan_coexist(self):
        prompt = self._worker_prompt(
            knowledge='## Product intent\n- users are traders',
            plan=RUNNER_PLAN_BLOCK.format(revision=1, plan='p'),
        )
        # Intent is standing background and lands BEFORE the ticket; the plan is
        # ticket-scoped context and lands after it.
        self.assertLess(prompt.index('Product intent'), prompt.index('THE TICKET BODY'))
        self.assertLess(prompt.index('THE TICKET BODY'), prompt.index('The approved plan'))


if __name__ == '__main__':
    unittest.main()
