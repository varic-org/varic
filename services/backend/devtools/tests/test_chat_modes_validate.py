"""Chat modes v1, CLOUD plane — the draft pre-flight, `POST /tickets/validate/`.

A real batch, refused ONE PRESS EARLIER. Twin of
orchestrator/tests/test_chat_modes_validate.py: the cloud plane had the identical defect, a
cloud project's drafts UI calls this route through the proxy, and a fix that lands on one
plane only is a fix with a half-life.

The invariant the feature rests on is that validate and create CANNOT DISAGREE — a pre-flight
that calls a batch clean and then watches creation refuse it would spend the user's trust and
still fail. Problems come back STRUCTURED, because a chip cannot be marked by prose.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_chat_modes_validate
"""

import json
import unittest

from django.contrib.auth.models import User
from django.test import Client, TestCase

from ..factories import mkproject
from ..models import DevToolsConversation, DevToolsTicket


class BatchPreflightTest(TestCase):
    """A real batch, refused ONE PRESS EARLIER — `POST /tickets/validate/`.

    Twin of orchestrator/tests/test_chat_modes_validate.py:BatchPreflightTest. It exists here for the
    reason the menu fix's twin does: the cloud plane had the identical defect, and a fix that
    lands on one plane only is a fix with a half-life. A cloud project's drafts UI calls the
    same route through the proxy, so it has to answer the same shape.

    Pinned: that exact scenario (a stream-19 batch naming a stream-14 prerequisite),
    and the invariant the feature rests on — validate and create cannot disagree. A
    pre-flight that calls a batch clean and then watches creation refuse it would spend the
    user's trust and still fail."""

    def setUp(self):
        from ..models import RunSession

        self.user = User.objects.create_user('maintainer', 'f@t.com', 'pw')
        self.project = mkproject(name='P', owner=self.user, github_repo='o/r')
        self.other_lane = RunSession.objects.create(
            owner=self.user,
            project=self.project,
            name='Fourteen',
            auto_close=False,
            status=RunSession.Status.ACTIVE,
            merge_state=RunSession.MergeState.IDLE,
        )
        self.lane = RunSession.objects.create(
            owner=self.user,
            project=self.project,
            name='Nineteen',
            auto_close=False,
            status=RunSession.Status.ACTIVE,
            merge_state=RunSession.MergeState.IDLE,
        )
        self.elsewhere = self._ticket('S14-001', self.other_lane)
        self.mine = self._ticket('S19-001', self.lane)
        self.conversation = DevToolsConversation.objects.create(
            project=self.project, owner=self.user, stream=self.lane
        )
        self.client = Client()
        self.client.force_login(self.user)

    def _ticket(self, tid, stream):
        DevToolsTicket.objects.create(
            id=tid,
            agent='',
            type='feature',
            status='ready',
            prerequisites=[],
            what_to_do='existing work',
            acceptance_criteria=[],
            notes='',
            owner=self.user,
            project=self.project,
            stream=stream,
        )
        return tid

    def _t(self, what, **kw):
        return {
            'what_to_do': what,
            'acceptance_criteria': [],
            'prerequisites': [],
            'notes': '',
            **kw,
        }

    def _post(self, path, tickets):
        return self.client.post(
            f'/api/devtools/tickets/{path}/?project_id={self.project.id}',
            data=json.dumps({'conversation_id': str(self.conversation.id), 'tickets': tickets}),
            content_type='application/json',
        )

    def _validate(self, tickets):
        resp = self._post('validate', tickets)
        self.assertEqual(resp.status_code, 200, resp.content)
        return resp.json()['problems']

    def test_the_cross_lane_prerequisite_is_named_before_anyone_presses_create(self):
        batch = [self._t('A'), self._t('B'), self._t('C', prerequisites=[self.elsewhere])]
        problems = self._validate(batch)

        self.assertEqual(1, len(problems), problems)
        problem = problems[0]
        # STRUCTURED, not a sentence: the UI marks the offending chip, and a chip cannot be
        # marked by prose.
        self.assertEqual('cross_lane', problem['kind'])
        self.assertEqual(2, problem['ticket_index'], 'the wrong draft would be marked')
        self.assertEqual('prerequisites', problem['field'])
        self.assertEqual(self.elsewhere, problem['value'])
        self.assertIn(self.elsewhere, problem['message'])
        self.assertIn('record the dependency in Notes', problem['message'])

        # The refusal is unchanged: the pre-flight is a courtesy, never the enforcement.
        refused = self._post('batch', batch)
        self.assertEqual(422, refused.status_code, refused.content)
        self.assertIn(self.elsewhere, refused.json()['detail'])

    def test_removing_the_chip_clears_the_problem(self):
        self.assertEqual(
            1, len(self._validate([self._t('A'), self._t('B', prerequisites=[self.elsewhere])]))
        )
        fixed = [self._t('A'), self._t('B')]
        self.assertEqual([], self._validate(fixed))
        self.assertEqual(200, self._post('batch', fixed).status_code)

    def test_a_clean_batch_validates_clean(self):
        self.assertEqual(
            [],
            self._validate(
                [
                    self._t('A', local_id='$T1', prerequisites=[self.mine]),
                    self._t('B', prerequisites=['$T1']),
                ]
            ),
        )

    def test_validating_writes_nothing(self):
        before = DevToolsTicket.objects.count()
        self._validate([self._t('A'), self._t('B', prerequisites=[self.elsewhere])])
        self._validate([self._t('A'), self._t('B')])
        self._validate([self._t('A', local_id='$X'), self._t('B', local_id='$X')])
        self.assertEqual(
            before, DevToolsTicket.objects.count(), 'the pre-flight created tickets — it is a READ'
        )

    def test_a_structural_problem_names_the_ticket_too(self):
        problems = self._validate([self._t('A', local_id='$T1'), self._t('B', local_id='$T1')])
        self.assertEqual(1, len(problems), problems)
        self.assertEqual('duplicate_local_id', problems[0]['kind'])
        self.assertEqual('local_id', problems[0]['field'])
        self.assertEqual(1, problems[0]['ticket_index'])

    def test_validate_and_create_can_never_disagree(self):
        """Both directions, over every refusal shape there is. The guarantee is structural —
        the create route refuses out of the same `_batch_problems` this route serialises —
        and this is what would catch anyone reintroducing a second copy of a rule."""
        cases = {
            'clean': [self._t('A'), self._t('B')],
            'same-lane prereq': [self._t('A', prerequisites=[self.mine])],
            'intra-batch symbol': [
                self._t('A', local_id='$T1'),
                self._t('B', prerequisites=['$T1']),
            ],
            'unknown ticket id': [self._t('A', prerequisites=['NOPE-999'])],
            'cross-lane prereq': [self._t('A', prerequisites=[self.elsewhere])],
            'duplicate local_id': [self._t('A', local_id='$T1'), self._t('B', local_id='$T1')],
            'unknown symbol': [self._t('A', prerequisites=['$MISSING'])],
            'cycle': [
                self._t('A', local_id='$T1', prerequisites=['$T2']),
                self._t('B', local_id='$T2', prerequisites=['$T1']),
            ],
        }
        for name, batch in cases.items():
            with self.subTest(case=name):
                clean = self._validate([dict(t) for t in batch]) == []
                created = self._post('batch', [dict(t) for t in batch])
                self.assertEqual(
                    clean,
                    created.status_code == 200,
                    f'{name}: validate said {"clean" if clean else "bad"} but '
                    f'create answered {created.status_code} — {created.content}',
                )

    def test_a_shipped_stream_is_reported_the_same_way(self):
        # The 409 the create path raises first. Not a property of any draft (hence no
        # ticket_index), but leaving it out would let this route call a batch clean that
        # creation then refuses — the exact defect it exists to close.
        from ..models import RunSession

        self.lane.status = RunSession.Status.CLOSED
        self.lane.save(update_fields=['status'])
        problems = self._validate([self._t('A')])
        self.assertEqual(1, len(problems), problems)
        self.assertEqual('stream_closed', problems[0]['kind'])
        self.assertIsNone(problems[0]['ticket_index'])
        self.assertEqual(409, self._post('batch', [self._t('A')]).status_code)


if __name__ == '__main__':
    unittest.main()
