"""Chat modes v1, CLOUD plane — the prerequisite LANE, one bug end to end.

A real run drove the whole plan flow on the desktop, approved four ticket drafts, and
creation failed with "S14-001 is in stream 14; ticket lane is stream 19". Three surfaces, in
the order the bug crossed them:

  1. **The menu** handed to the extraction model must be EXACTLY the set creation accepts —
     same lane, open only. Listing the whole project invites the model to pick precisely what
     creation forbids.
  2. **The refusal** is the last thing between a hallucinated prereq and a half-built batch,
     so it names the offender and says what to do — and is byte-identical to the local
     plane's, because a plane that refused differently would teach two rules for one.
  3. **The recovery**: a batch refused AFTER the build stamp used to leave the plan stamped
     with no tickets, and every retry then answered "already been built" with nothing behind
     it, forever. There is no button in the UI that gets out of that.

Local was fixed first; all three live here because the cloud plane had the identical defect,
and a fix that lands on one plane only is a fix with a half-life.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_chat_modes_lanes
"""

import json
import unittest

from django.contrib.auth.models import User
from django.test import Client, TestCase

from .. import plans as plans_mod
from ..api import _cross_lane_message, _extraction_system_prompt, _prereq_candidates
from ..factories import mkproject
from ..harness.chat_modes import _conv, _plan
from ..models import DevToolsConversation, DevToolsTicket


# ─────────────── the prerequisite menu is the lane, and only the lane ─────────
class ExtractionPrereqMenuTest(TestCase):
    """The menu handed to the extraction model must be EXACTLY the set creation accepts.

    A real run drove the whole plan flow on the desktop, approved four ticket drafts, and
    creation failed with "S14-001 is in stream 14; ticket lane is stream 19". The prompt had
    listed every open ticket in the PROJECT while `_assert_prereqs_same_lane` refuses any
    prereq outside the new ticket's lane — the model was invited to pick precisely what
    creation forbids. Dogfood F20's shape one dimension over (F20 was `done` tickets being
    offered), so both filters are pinned here together.

    Local was fixed first; this file exists because the cloud plane had the identical defect
    and a fix that landed on one plane only is a fix with a half-life."""

    def setUp(self):
        from ..models import RunSession

        self.user = User.objects.create_user('maintainer', 'f@t.com', 'pw')
        self.project = mkproject(name='P', owner=self.user, github_repo='o/r')
        self.lane_a = RunSession.objects.create(
            owner=self.user,
            project=self.project,
            name='A',
            auto_close=False,
            status=RunSession.Status.ACTIVE,
            merge_state=RunSession.MergeState.IDLE,
        )
        self.lane_b = RunSession.objects.create(
            owner=self.user,
            project=self.project,
            name='B',
            auto_close=False,
            status=RunSession.Status.ACTIVE,
            merge_state=RunSession.MergeState.IDLE,
        )

    def _ticket(self, tid, stream=None, status='ready'):
        DevToolsTicket.objects.create(
            id=tid,
            agent='',
            type='feature',
            status=status,
            prerequisites=[],
            what_to_do='do',
            acceptance_criteria=[],
            notes='',
            owner=self.user,
            project=self.project,
            stream=stream,
        )
        return tid

    def _prompt(self, stream=None):
        conv = DevToolsConversation.objects.create(
            project=self.project, owner=self.user, stream=stream
        )
        return _extraction_system_prompt(self.project, conv, '')

    def test_a_stream_conversation_never_sees_another_streams_tickets(self):
        theirs = self._ticket('S1-001', stream=self.lane_a)
        mine = self._ticket('S2-001', stream=self.lane_b)
        prompt = self._prompt(stream=self.lane_b)
        self.assertIn(mine, prompt)
        self.assertNotIn(
            theirs, prompt, 'the model was offered a prerequisite creation would refuse'
        )

    def test_a_general_conversation_sees_only_general_tickets(self):
        # NULL is a lane like any other — the direction a naive `if stream_id:` would skip.
        theirs = self._ticket('S1-001', stream=self.lane_a)
        mine = self._ticket('GE-001')
        prompt = self._prompt()
        self.assertIn(mine, prompt)
        self.assertNotIn(theirs, prompt)

    def test_a_lane_with_no_open_tickets_renders_none_yet(self):
        # The whole-project menu hid this: a brand-new lane always looked populated.
        self._ticket('S1-001', stream=self.lane_a)
        self.assertIn('(none yet)', self._prompt(stream=self.lane_b))

    def test_done_tickets_stay_out_of_the_menu(self):
        # F20, still fixed. A same-lane ticket is a candidate only while it is OPEN.
        closed = self._ticket('S1-001', stream=self.lane_a, status='done')
        open_one = self._ticket('S1-002', stream=self.lane_a)
        prompt = self._prompt(stream=self.lane_a)
        self.assertIn(open_one, prompt)
        self.assertNotIn(closed, prompt)

    def test_the_prompt_names_the_lane_the_way_the_refusal_does(self):
        # One vocabulary. A prompt saying "the General lane" while the refusal says
        # "General" makes the user reconcile two names for one thing.
        self.assertIn(
            f'in this lane (workstream {self.lane_a.id})', self._prompt(stream=self.lane_a)
        )
        self.assertIn('in this lane (General)', self._prompt())

    def test_the_candidate_menu_is_byte_identical_to_the_local_plane(self):
        # The two menus are built by different ORMs over different stores; what has to
        # match is the RENDERED block, which is all the model ever sees.
        self._ticket('S1-001', stream=self.lane_a)
        self._ticket('S1-002', stream=self.lane_a, status='done')
        self._ticket('GE-001')
        rows = [
            {'id': 'S1-001', 'status': 'ready', 'stream_id': self.lane_a.id, 'what_to_do': 'do'},
            {'id': 'S1-002', 'status': 'done', 'stream_id': self.lane_a.id, 'what_to_do': 'do'},
            {'id': 'GE-001', 'status': 'ready', 'stream_id': None, 'what_to_do': 'do'},
        ]
        local = '\n'.join(
            f'- {t["id"]}: {t["what_to_do"][:80]}'
            for t in rows
            if t['status'] != 'done' and t['stream_id'] == self.lane_a.id
        )
        self.assertEqual(
            _prereq_candidates(
                self.project,
                DevToolsConversation(project=self.project, owner=self.user, stream=self.lane_a),
            ),
            local,
        )


class CrossLaneRefusalCopyTest(TestCase):
    """The refusal is the last thing between a hallucinated prereq and a half-built batch,
    and the old one read as a stack-trace sentence. It must NAME the offender
    and say what to do — and must never be replaced by silently dropping the prereq, which
    would throw away a dependency the model believed was real."""

    def test_one_offender_names_it_and_offers_both_ways_out(self):
        msg = _cross_lane_message([('S14-001', 14)], 19)
        self.assertIn('S14-001', msg)
        self.assertIn('stream 14', msg)
        self.assertIn('stream 19', msg)
        self.assertIn('remove S14-001', msg)
        self.assertIn('record the dependency in Notes', msg)
        self.assertIn('create these tickets in workstream 14 instead', msg)

    def test_general_is_spelled_out_not_shown_as_none(self):
        msg = _cross_lane_message([('GE-001', None)], 19)
        self.assertIn('General', msg)
        self.assertNotIn('None', msg)

    def test_offenders_in_two_different_lanes_drop_the_move_suggestion(self):
        msg = _cross_lane_message([('S14-001', 14), ('GE-001', None)], 19)
        self.assertIn('S14-001 is in workstream 14', msg)
        self.assertIn('GE-001 is in General', msg)
        self.assertNotIn('instead', msg)


class BuildFailureRecoveryTest(TestCase):
    """A FAILED Build must leave the plan buildable — the local plane's invariant, now
    asserted here because the cloud plane did NOT have it.

    `_claim_plan_for_build` stamps `built_at` before the tickets exist, and that ordering is
    load-bearing: it is the only thing that makes two simultaneous presses produce one batch.
    But the cross-lane check used to run per-ticket AFTER the stamp, so a batch naming a
    prerequisite in another lane left the plan stamped with an empty ticket list — and every
    retry then answered "already been built" with nothing behind it, forever. There is no
    button in the UI that gets out of that.

    Which is the same bug one step further along: the extraction menu is what put the
    cross-lane id in the batch, and this is what the batch then did to the plan."""

    def setUp(self):
        from ..models import RunSession

        self.user = User.objects.create_user('maintainer', 'f@t.com', 'pw')
        self.project = mkproject(name='P', owner=self.user, github_repo='o/r')
        self.conversation = _conv(self.project, self.user)
        self.plan = _plan(self.project, self.conversation, content='THE APPROVED PLAN')
        self.other_lane = RunSession.objects.create(
            owner=self.user,
            project=self.project,
            name='Other',
            auto_close=False,
            status=RunSession.Status.ACTIVE,
            merge_state=RunSession.MergeState.IDLE,
        )
        self.client = Client()
        self.client.force_login(self.user)

    def _batch(self, tickets, plan_id=None):
        return self.client.post(
            f'/api/devtools/tickets/batch/?project_id={self.project.id}',
            data=json.dumps(
                {
                    'conversation_id': str(self.conversation.id),
                    'plan_id': self.plan.message_id if plan_id is None else plan_id,
                    'tickets': tickets,
                }
            ),
            content_type='application/json',
        )

    def _t(self, what, **kw):
        return {
            'what_to_do': what,
            'acceptance_criteria': [],
            'prerequisites': [],
            'notes': '',
            **kw,
        }

    def _cross_lane_ticket(self):
        return DevToolsTicket.objects.create(
            id='S9-001',
            agent='',
            type='feature',
            status='ready',
            prerequisites=[],
            what_to_do='in another lane',
            acceptance_criteria=[],
            notes='',
            owner=self.user,
            project=self.project,
            stream=self.other_lane,
        )

    def test_a_cross_lane_prerequisite_leaves_the_plan_buildable(self):
        other = self._cross_lane_ticket()
        resp = self._batch([self._t('A'), self._t('B', prerequisites=[other.id])])
        self.assertEqual(resp.status_code, 422, resp.content)
        # The refusal reads as guidance, and it names the offender.
        detail = resp.json()['detail']
        self.assertIn(other.id, detail)
        self.assertIn('record the dependency in Notes', detail)
        # The plan was NOT stamped, and nothing was half-created.
        self.assertIsNone(plans_mod.read_plan(self.project, self.plan.message_id).built_at)
        self.assertEqual(DevToolsTicket.objects.exclude(id=other.id).count(), 0)
        # And the retry actually WORKS — the whole point.
        ok = self._batch([self._t('A')])
        self.assertEqual(ok.status_code, 200, ok.content)
        self.assertEqual(ok.json()[0]['plan_id'], self.plan.message_id)

    def test_a_failing_batch_without_a_plan_still_refuses_the_same_way(self):
        other = self._cross_lane_ticket()
        resp = self._batch([self._t('A'), self._t('B', prerequisites=[other.id])], plan_id='')
        self.assertEqual(resp.status_code, 422, resp.content)
        self.assertEqual(DevToolsTicket.objects.exclude(id=other.id).count(), 0)

    def test_a_same_lane_prerequisite_still_builds(self):
        # The guard must refuse the cross-lane case ONLY — a legitimate cross-batch prereq
        # in the conversation's own lane (General here) is exactly what the menu offers.
        mine = DevToolsTicket.objects.create(
            id='GE-001',
            agent='',
            type='feature',
            status='ready',
            prerequisites=[],
            what_to_do='same lane',
            acceptance_criteria=[],
            notes='',
            owner=self.user,
            project=self.project,
            stream=None,
        )
        resp = self._batch([self._t('A', prerequisites=[mine.id])])
        self.assertEqual(resp.status_code, 200, resp.content)

    def test_the_stamp_still_makes_two_concurrent_presses_produce_one_batch(self):
        # The reason the stamp exists at all. Hoisting validation in front of it must not
        # reopen the race it closes: a fix that traded a rare dead plan for a routine
        # double batch would be a worse deal than the bug.
        first = self._batch([self._t('A')])
        second = self._batch([self._t('A again')])
        self.assertEqual(first.status_code, 200, first.content)
        self.assertEqual(second.status_code, 409, second.content)
        self.assertEqual(second.json()['detail']['tickets'], [r['id'] for r in first.json()])
        self.assertEqual(DevToolsTicket.objects.count(), 1)


if __name__ == '__main__':
    unittest.main()
